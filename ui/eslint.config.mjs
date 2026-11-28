import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";
import simpleImportSort from "eslint-plugin-simple-import-sort";
import unusedImports from "eslint-plugin-unused-imports";
const eslintConfig = [
  // Ignore auto-generated hey-api client files
  { ignores: ["src/client/client/", "src/client/core/", "src/client/client.gen.ts", "src/client/sdk.gen.ts", "src/client/types.gen.ts", "src/client/index.ts"] },
  ...nextVitals,
  ...nextTs,
  {
    // eslint-config-next 16 (needed for ESLint 10) ships newer eslint-plugin-react-hooks
    // rules (React Compiler style) and one new @next rule. The app was written without
    // them and they flag ~120 existing patterns (setState in effects, refs read during
    // render, ...). They are off to keep the lint contract unchanged; turn them on one
    // at a time as the code is cleaned up.
    rules: {
      "react-hooks/set-state-in-effect": "off",
      "react-hooks/error-boundaries": "off",
      "react-hooks/refs": "off",
      "react-hooks/static-components": "off",
      "react-hooks/immutability": "off",
      "react-hooks/preserve-manual-memoization": "off",
      "react-hooks/purity": "off",
      "react-hooks/incompatible-library": "off",
      "@next/next/no-location-assign-relative-destination": "off",
    },
  },
  {
    plugins: {
      "simple-import-sort": simpleImportSort,
      "unused-imports": unusedImports,
    },
    rules: {
      /* formatting / layout */
      "no-multiple-empty-lines": ["error", { max: 2, maxBOF: 1, maxEOF: 1 }],
      "eol-last": ["error", "always"],
      "no-trailing-spaces": "error",

      /* imports */
      "simple-import-sort/imports": "error",
      "simple-import-sort/exports": "error",
      "unused-imports/no-unused-imports": "error",
      "unused-imports/no-unused-vars": ["warn", { vars: "all", args: "after-used" }],

    },
    languageOptions: {
      sourceType: "module",
      ecmaVersion: "latest"
    }
  }
];

export default eslintConfig;
