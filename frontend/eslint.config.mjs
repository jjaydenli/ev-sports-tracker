// React's own hooks rules, including the React Compiler's checks (refs, purity, effects).
import reactHooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

export default [
  { ignores: [".next/**", "node_modules/**", "next-env.d.ts"] },
  {
    files: ["**/*.{ts,tsx}"],
    languageOptions: { parser: tseslint.parser },
  },
  reactHooks.configs.flat["recommended-latest"],
];
