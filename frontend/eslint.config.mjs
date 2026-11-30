import nextVitals from "eslint-config-next/core-web-vitals";
import nextTypescript from "eslint-config-next/typescript";
import { architecturePlugin } from "./scripts/architecture-rules.mjs";
const config = [
  ...nextVitals,
  ...nextTypescript,
  {
    files: ["src/**/*.{ts,tsx}"],
    ignores: [
      "src/**/*.test.ts",
      "src/**/*.test.tsx",
      "src/shared/contracts/generated/**",
    ],
    plugins: { architecture: architecturePlugin },
    rules: { "architecture/boundaries": "error" },
  },
  {
    ignores: [
      ".next/**",
      "node_modules/**",
      "src/shared/contracts/generated/**",
      "next-env.d.ts",
    ],
  },
];
export default config;
