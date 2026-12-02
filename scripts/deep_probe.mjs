// R-035 の下調べ: 網の価値の出力の意味（logit → [-1, 1]）と、学習用の入力の作り方を確かめ、
// Python（scripts/deep_torch.py）と突き合わせるための局面と網の出力を書き出す。Actions でだけ動かす。
//   node scripts/deep_probe.mjs '{"out":"out/probe.json","positions":24}'
import { fileURLToPath } from "node:url";
import { writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { loadCcarcassonne } from "../web/deep/ccarcassonne.mjs";

const require = createRequire(import.meta.url);
const ort = require("onnxruntime-node");
const api = require("../web/carcassonne_engine.js");
const data = require("../docs/play_data.js");
const args = { out: `${process.env.RESEARCH_OUT || "out"}/probe.json`, positions: 24, ...JSON.parse(process.argv[2] || "{}") };
const cc = await loadCcarcassonne();
const session = await ort.InferenceSession.create(fileURLToPath(new URL("../docs/deep/model.onnx", import.meta.url)));
const engine = new api.Engine(data.tables);
const obs = new cc.Observer();
const out = { valueMap: [], positions: [] };

// 価値: logit x を postprocess に通した値
{
  const g = new cc.Game();
  g.drawRandom(() => 0.3);
  const v = obs.encode(g, 0, 32);
  for (const x of [-4, -2, -1, -0.5, 0, 0.5, 1, 2, 4]) {
    const r = obs.postprocess(new Float32Array(v.policy.length), Float32Array.from([x]));
    out.valueMap.push([x, r.values[0]]);
  }
  g.free();
}
// 乱択で進めた局面を符号化し、網の出力と一緒に書き出す
let seed = 1;
while (out.positions.length < args.positions) {
  const deck = engine.shuffledDeck(seed), S = engine.newGame(deck);
  engine.rng = new api.Rng(seed + 1);
  const g = new cc.Game();
  const plies = 6 + (seed * 13) % 60;
  let drawn = 0;
  const sync = () => { for (const t of Array.from(S.deck.subarray(drawn, S.sc[api.SC_DRAW]))) if (g.phase === 0) g.draw(t); drawn = S.sc[api.SC_DRAW]; };
  sync();
  const bridge = { toMove: ([cell, gi, piece]) => { const [x, y] = api.xyOf(cell); const ti = engine.gTi[gi], rot = engine.gVi[gi]; return cc.packMove(x, y, rot, piece < 0 ? 0 : cc.slotOfPiece(ti, rot, piece)); } };
  for (let k = 0; k < plies && !S.sc[api.SC_OVER]; k++) {
    const m = engine.randomMove(S, 0.5);
    g.apply(bridge.toMove(m));
    engine.applyMove(S, m[0], m[1], m[2]);
    sync();
  }
  if (!S.sc[api.SC_OVER]) {
    const v = obs.encode(g, 0, 32);
    const res = await session.run({
      tokens: new ort.Tensor("float32", v.tokens.slice(), [1, v.t, 88]), coords: new ort.Tensor("int32", v.coords.slice(), [1, v.t, 2]),
      n_tokens: new ort.Tensor("int32", v.nTokens.slice(), [1]), globals: new ort.Tensor("float32", v.globals.slice(), [1, 60]),
    });
    const legal = g.legalMoves();
    out.positions.push({
      t: v.t, tokens: Array.from(v.tokens), coords: Array.from(v.coords), nTokens: v.nTokens[0], globals: Array.from(v.globals),
      legalIds: Array.from(v.legalIds), legalMoves: Array.from(legal), phase: v.phase[0],
      policy: Array.from(res.policy.data), value: Array.from(res.value.data),
      nonzeroTokens: Array.from(v.tokens).filter((x) => x !== 0).length,
    });
  }
  g.free();
  seed++;
}
out.inputNames = session.inputNames;
out.outputNames = session.outputNames;
writeFileSync(args.out, JSON.stringify(out));
console.log("valueMap", JSON.stringify(out.valueMap));
console.log("positions", out.positions.length, "t", out.positions.map((p) => p.t).join(","), "legal==ids", out.positions.every((p) => p.legalIds.length === p.legalMoves.length));
console.log("nonzero tokens / total", out.positions.map((p) => `${p.nonzeroTokens}/${p.tokens.length}`).slice(0, 5).join(" "));
