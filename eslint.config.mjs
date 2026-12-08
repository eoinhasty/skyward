// The launcher's scripts are plain <script> tags that share one global scope, loaded in the order
// index.html lists them. ESLint checks each file alone, so every file is told the names the other
// files declare at the top level; anything else undefined is a real mistake.
import js from "@eslint/js";
import globals from "globals";
import * as espree from "espree";
import { readFileSync, readdirSync } from "node:fs";

const DIR = "skyward/launcher";
const FILES = ["smoke.js", ...readdirSync(`${DIR}/js`).map((f) => `js/${f}`)].filter((f) => f.endsWith(".js"));
// the names each file declares at the top level, read with ESLint's own parser
const names = (pattern) =>
  pattern.type === "Identifier"
    ? [pattern.name]
    : pattern.type === "ObjectPattern"
      ? pattern.properties.flatMap((p) => names(p.value ?? p.argument))
      : pattern.type === "ArrayPattern"
        ? pattern.elements.filter(Boolean).flatMap(names)
        : names(pattern.left ?? pattern.argument);
const declared = Object.fromEntries(
  FILES.map((f) => {
    const ast = espree.parse(readFileSync(`${DIR}/${f}`, "utf8"), { ecmaVersion: "latest", sourceType: "script" });
    const top = ast.body.flatMap((n) =>
      n.type === "VariableDeclaration" ? n.declarations.flatMap((d) => names(d.id)) : n.id ? [n.id.name] : [],
    );
    return [f, top];
  }),
);

export default [
  { ignores: ["node_modules/", "archive/", ".selftest/", "**/assets/", "src-tauri/target/", "src-tauri/gen/"] },
  js.configs.recommended,
  {
    files: [`${DIR}/**/*.js`],
    languageOptions: { sourceType: "script", globals: globals.browser },
    rules: {
      // top-level names are used by the other files, so only locals count as unused
      "no-unused-vars": ["error", { vars: "local", args: "none", caughtErrors: "none" }],
      // a top-level name may shadow a browser global such as `when`; the script's own one wins
      "no-redeclare": ["error", { builtinGlobals: false }],
    },
  },
  ...FILES.map((f) => ({
    files: [`${DIR}/${f}`],
    languageOptions: {
      globals: Object.fromEntries(
        Object.entries(declared)
          .filter(([g]) => g !== f)
          .flatMap(([, names]) => names.filter((n) => !declared[f].includes(n)).map((n) => [n, "writable"])),
      ),
    },
  })),
  { files: ["*.mjs"], languageOptions: { globals: globals.node } },
  // the app's own script, put into the page by src-tauri (the top bar)
  { files: ["src-tauri/src/*.js"], languageOptions: { sourceType: "script", globals: globals.browser } },
];
