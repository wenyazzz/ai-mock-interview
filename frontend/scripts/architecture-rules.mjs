import path from "node:path";

function moduleName(filename) {
  return filename.replaceAll("\\", "/").match(/\/src\/modules\/([^/]+)\//)?.[1];
}

function resolveSource(filename, source) {
  const normalized = filename.replaceAll("\\", "/");
  const src = normalized.slice(0, normalized.indexOf("/src/") + 5);
  if (source.startsWith("@/")) return `${src}${source.slice(2)}`;
  if (source.startsWith("."))
    return path.resolve(path.dirname(filename), source).replaceAll("\\", "/");
  return null;
}

const boundaries = {
  meta: {
    type: "problem",
    schema: [],
    messages: {
      cross:
        "跨业务模块只能引用对方的 api.ts 或 types.ts；组合组件放在 app 路由适配层。",
      shared: "shared 必须独立于业务模块、页面和布局。",
      transport: "只有模块 api.ts 可以调用共享请求封装。",
      fetch: "HTTP 请求只能在 shared/request.ts 中执行。",
      url: "业务 HTTP 路径只能在所属模块 api.ts 中定义。",
    },
  },
  create(context) {
    const filename = context.filename.replaceAll("\\", "/");
    const owner = moduleName(filename);
    const isApi = /\/src\/modules\/[^/]+\/api\.ts$/.test(filename);
    const isRequest = filename.endsWith("/src/shared/request.ts");
    const isUi = /\/src\/modules\/[^/]+\/(pages|components|hooks)\//.test(
      filename,
    );
    function checkImport(node, value) {
      if (typeof value !== "string") return;
      const resolved = resolveSource(filename, value);
      if (!resolved) return;
      const target = moduleName(`${resolved}.ts`);
      if (
        owner &&
        target &&
        owner !== target &&
        !/\/modules\/[^/]+\/(api|types)(\.ts)?$/.test(resolved)
      ) {
        context.report({ node, messageId: "cross" });
      }
      if (
        filename.includes("/src/shared/") &&
        /\/src\/(modules|app|layouts)\//.test(resolved)
      ) {
        context.report({ node, messageId: "shared" });
      }
      if (/\/shared\/request(\.ts)?$/.test(resolved) && !isApi && !isRequest) {
        context.report({ node, messageId: "transport" });
      }
    }
    function checkUrl(node, value) {
      if (
        isUi &&
        typeof value === "string" &&
        /^\/(api\/v1|model-configs|model-assignments|model-presets|speech(?:-settings|\/)|job-targets|knowledge-bases|knowledge-documents|knowledge-generations|questions\/|stats\/trend)/.test(
          value,
        )
      ) {
        context.report({ node, messageId: "url" });
      }
    }
    return {
      ImportDeclaration(node) {
        checkImport(node, node.source.value);
      },
      ExportNamedDeclaration(node) {
        if (node.source) checkImport(node, node.source.value);
      },
      ExportAllDeclaration(node) {
        checkImport(node, node.source.value);
      },
      ImportExpression(node) {
        if (node.source.type === "Literal")
          checkImport(node, node.source.value);
      },
      CallExpression(node) {
        if (
          !isRequest &&
          ((node.callee.type === "Identifier" &&
            ["fetch", "axios"].includes(node.callee.name)) ||
            (node.callee.type === "MemberExpression" &&
              node.callee.property.type === "Identifier" &&
              node.callee.property.name === "fetch"))
        ) {
          context.report({ node, messageId: "fetch" });
        }
      },
      Literal(node) {
        checkUrl(node, node.value);
      },
      TemplateLiteral(node) {
        checkUrl(node, node.quasis[0]?.value.cooked);
      },
    };
  },
};

export const architecturePlugin = { rules: { boundaries } };
