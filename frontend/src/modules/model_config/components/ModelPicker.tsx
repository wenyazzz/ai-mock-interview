"use client";

import styles from "@/modules/model_config/components/ModelPicker.module.css";
import {
  modelSourceKey,
  useModelDiscovery,
  type ModelCatalog,
  type ModelCatalogEntry,
  type ModelDiscoverySource,
} from "@/modules/model_config/hooks/model-discovery";
import { ErrorMessage } from "@/shared/components/ui";
import { ApiError } from "@/shared/errors";
import { ListFilter, LoaderCircle, RefreshCw } from "lucide-react";
import { useState } from "react";

export type ModelPickerProps = {
  id: string;
  label: string;
  value: string;
  onChange: (value: string, entry?: ModelCatalogEntry) => void;
  source: ModelDiscoverySource;
  onResolved?: (catalog: ModelCatalog) => void;
};

export function ModelPicker({
  id,
  label,
  value,
  onChange,
  source,
  onResolved,
}: ModelPickerProps) {
  const discovery = useModelDiscovery(source);
  const sourceKey = modelSourceKey(source);
  const [searchState, setSearchState] = useState({ sourceKey, query: "" });
  const [manualSource, setManualSource] = useState<string | null>(null);
  if (
    searchState.sourceKey !== sourceKey &&
    discovery.canonicalKey !== sourceKey
  )
    setSearchState({ sourceKey, query: "" });
  const query = searchState.query;
  const manual = manualSource === sourceKey;
  const unsupported =
    discovery.error instanceof ApiError &&
    discovery.error.code === "MODEL_DISCOVERY_UNSUPPORTED";
  const items = discovery.catalog?.items || [];
  const filtered = items.filter((item) =>
    `${item.id} ${item.name}`
      .toLocaleLowerCase()
      .includes(query.trim().toLocaleLowerCase()),
  );
  const currentListed = items.some((item) => item.id === value);
  const selected = items.find((item) => item.id === value);

  async function fetchModels() {
    const catalog = await discovery.discover();
    if (catalog) {
      setManualSource(null);
      onResolved?.(catalog);
    }
  }

  return (
    <div className={`field ${styles.picker}`}>
      <label className="label" htmlFor={id}>
        {label}
      </label>
      <div className={styles.controls}>
        {manual ? (
          <input
            id={id}
            className="input"
            value={value}
            maxLength={100}
            placeholder="填写服务实际支持的模型 ID"
            onChange={(event) => onChange(event.target.value)}
          />
        ) : (
          <select
            id={id}
            className="select"
            value={value}
            disabled={!items.length}
            onChange={(event) => {
              const model = items.find(
                (item) => item.id === event.target.value,
              );
              if (model) onChange(model.id, model);
            }}
          >
            <option value="">
              {items.length ? "请选择模型" : "先获取模型列表"}
            </option>
            {value && !currentListed && (
              <option value={value}>{value} · 当前填写的模型</option>
            )}
            {filtered.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name !== item.id ? `${item.name} · ${item.id}` : item.id}
              </option>
            ))}
            {selected && !filtered.some((item) => item.id === selected.id) && (
              <option value={selected.id}>{selected.id} · 当前选择</option>
            )}
          </select>
        )}
        <button
          type="button"
          className="btn btn-outline"
          disabled={discovery.status === "loading"}
          onClick={fetchModels}
        >
          {discovery.status === "loading" ? (
            <LoaderCircle className="spin" size={15} />
          ) : discovery.catalog ? (
            <RefreshCw size={15} />
          ) : (
            <ListFilter size={15} />
          )}
          {discovery.status === "loading"
            ? "正在获取…"
            : discovery.catalog
              ? "刷新模型列表"
              : "获取模型列表"}
        </button>
      </div>
      {items.length > 0 && (
        <>
          <label className="sr-only" htmlFor={`${id}-search`}>
            搜索{label}
          </label>
          <input
            id={`${id}-search`}
            className="input"
            type="search"
            value={query}
            placeholder={`搜索 ${items.length} 个可用模型`}
            onChange={(event) =>
              setSearchState({ sourceKey, query: event.target.value })
            }
          />
          <span className="hint" role="status">
            {query.trim()
              ? `找到 ${filtered.length} 个匹配模型`
              : `从当前服务获取到 ${items.length} 个模型`}
            {!filtered.length && "，请调整搜索词。"}
          </span>
        </>
      )}
      {discovery.status === "idle" && (
        <span className="hint">
          填写服务地址后获取实际模型，选择列表中的模型再测试连接。
          {value && "已保留当前模型，获取目录不会替你更换。"}
        </span>
      )}
      {discovery.status === "empty" && (
        <p className="hint" role="status">
          服务未返回可用模型。请确认服务已加载模型、账号有访问权限，再刷新列表。
        </p>
      )}
      {discovery.status === "loading" && (
        <p className="hint" role="status">
          正在查询当前服务的模型目录…
        </p>
      )}
      {!!discovery.error && (
        <div>
          <ErrorMessage error={discovery.error} />
          <div className="row wrap mt8">
            <button
              type="button"
              className="link-btn small"
              onClick={fetchModels}
            >
              重试获取
            </button>
            {unsupported && !manual && (
              <button
                type="button"
                className="link-btn small"
                onClick={() => setManualSource(sourceKey)}
              >
                服务不支持目录，手动填写模型名
              </button>
            )}
          </div>
        </div>
      )}
      {manual && (
        <span className="hint">
          服务没有模型目录。请从该服务的配置或文档取得真实模型 ID，再测试连接。
        </span>
      )}
      {items.length > 0 && value && !currentListed && (
        <span className="warn small">
          当前填写的模型未出现在这份目录中。已保留原值，请确认服务支持它，或从列表重新选择。
        </span>
      )}
    </div>
  );
}
