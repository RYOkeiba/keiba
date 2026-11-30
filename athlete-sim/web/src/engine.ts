/**
 * athlete-sim エンジン本体(../../src)への唯一の入り口。
 * コンポーネント側はこのファイル経由でエンジンの型・関数にアクセスし、
 * 相対パスを各コンポーネントに書き散らさないようにする。
 * エンジン本体のソース自体は変更していない(data.jsの参照だけがvite.config.tsのaliasで
 * data.browser.tsに差し替わる)。
 */
export * from "../../src/index.js";
