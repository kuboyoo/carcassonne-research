// AIの思考を画面とは別のスレッドで行う（docs/play.html から使う。web/play_local.js の runJob を呼ぶだけ）。
"use strict";
// 読むスクリプトは画面と同じ版（?v=）にする（play_local.js の workerUrl）。同じ置き場所の .js だけを受け付ける
const SCRIPT_Q = new URLSearchParams(self.location.search);
const pick = (key, name) => {
  const v = SCRIPT_Q.get(key);
  return v && new RegExp("^" + name.replace(".", "\\.") + "(\\?v=[0-9a-f]+)?$").test(v) ? v : name;
};
importScripts(pick("d", "play_data.js"), pick("e", "carcassonne_engine.js"), pick("l", "play_local.js"));
const ENGINE = new self.Carcassonne.Engine(self.PLAY_DATA.tables);
self.onmessage = e => {
  try {
    const result = self.CarcassonneLocal.runJob(ENGINE, self.PLAY_DATA, e.data);
    self.postMessage({ id: e.data.id, result });
  } catch (err) {
    self.postMessage({ id: e.data.id, error: String(err && err.message ? err.message : err) });
  }
};
