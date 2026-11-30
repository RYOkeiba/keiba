import { fileURLToPath } from "node:url";
import path from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

// エンジン本体(../src/*.ts)は相対パス "./data.js" で data.ts を参照している(Node向け、node:fs使用)。
// PDCA#1/#2のエンジンのソースには一切手を加えず、ブラウザ向けの参照先だけを
// data.browser.ts (Vite標準の静的JSON importで実装、node:fs不使用)に差し替える。
export default defineConfig({
  // GitHub Pagesのプロジェクトページ(https://<user>.github.io/<repo>/)や、
  // dist/をそのままコピーした単一フォルダ配信など、ルート("/")以外の場所に
  // 置かれても動くように、アセット参照を相対パスにする(PDCA#4)。
  base: "./",
  plugins: [react()],
  resolve: {
    alias: [
      {
        // エンジン側の全ファイルは同じディレクトリの兄弟として "./data.js" という
        // 同一の相対指定子でimportしているため、指定子全体に完全一致させる
        // (部分一致だと replace() が先頭の "./" を残してしまい解決に失敗する)。
        find: /^\.\/data\.js$/,
        replacement: path.resolve(__dirname, "../src/data.browser.ts"),
      },
    ],
  },
});
