import nextConfig from "eslint-config-next";

const config = [
  ...nextConfig,
  {
    ignores: [".next/**", "node_modules/**", "coverage/**", "postcss.config.mjs", "eslint.config.mjs"],
  },
];

export default config;
