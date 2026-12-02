// R-035: シャラクソンヌ同士の自己対戦の記録（scripts/deep_selfplay.mjs）を、網の学習用の配列に直す。
// 学習（scripts/deep_train.py）は Python なので、局面の符号化（ccarcassonne の WASM）はここで済ませる。
//   node scripts/deep_dataset.mjs '{"inputs":["a.jsonl","b.jsonl"],"out":"data/ds","sym":true}'
// 書き出すもの（out/ の下、すべて little endian）:
//   index.json        {n, games, t: [...], g: [...]}  局面ごとの t（トークン数、32 の倍数）と対局の通し番号 g
//   tokens.f16        各局面 t*88（半精度。値は 0/1 と小さな実数）
//   coords.i16        各局面 t*2
//   ntok.i32 / glob.f16（各局面 60）
//   legal.i32 / loff.i32  合法手の policy の位置（t*56 の平らな番号）と、局面ごとの始まり（n+1）
//   pi.f32            合法手ごとの目標の確率（訪問数の割合、legal と同じ並び）
//   z.f32             手番側から見た終局の結果（勝ち 1・負け -1・引き分け 0）。網の価値は tanh(logit)（deep_probe で確認）
//   margin.f32        手番側から見た終局の点差（参考）
// 対称（盤の回転・裏返し 8通り）は sym:true なら局面ごとに乱数で選ぶ（合法手の並びは対称に依らない）。
import { createReadStream, mkdirSync, openSync, writeSync, closeSync, writeFileSync } from "node:fs";
import { createInterface } from "node:readline";
import { createRequire } from "node:module";
import { loadCcarcassonne } from "../web/deep/ccarcassonne.mjs";
import { ResearchBridge } from "../web/deep/research.mjs";

const require = createRequire(import.meta.url);
const api = require("../web/carcassonne_engine.js");
const data = require("../docs/play_data.js");
const args = { inputs: [], out: "out/ds", sym: true, seed: 1, ...JSON.parse(process.argv[2] || "{}") };
const cc = await loadCcarcassonne();
const engine = new api.Engine(data.tables);
const bridge = new ResearchBridge(cc, api, engine);
const obs = new cc.Observer();
mkdirSync(args.out, { recursive: true });
const files = {};
for (const name of ["tokens.f16", "coords.i16", "ntok.i32", "glob.f16", "legal.i32", "loff.i32", "pi.f32", "z.f32", "margin.f32"])
  files[name] = openSync(`${args.out}/${name}`, "w");
const put = (name, typed) => writeSync(files[name], new Uint8Array(typed.buffer, typed.byteOffset, typed.byteLength));

// float32 → float16（丸めは最近接）
const f32 = new Float32Array(1), u32 = new Uint32Array(f32.buffer);
function toHalf(arr) {
  const out = new Uint16Array(arr.length);
  for (let i = 0; i < arr.length; i++) {
    f32[0] = arr[i];
    const x = u32[0], sign = (x >>> 16) & 0x8000;
    let e = ((x >>> 23) & 0xff) - 127 + 15, m = x & 0x7fffff;
    if (e <= 0) out[i] = sign;  // 小さすぎる値は 0
    else if (e >= 31) out[i] = sign | 0x7c00;
    else {
      m += 0x1000;  // 丸め
      if (m & 0x800000) { m = 0; e += 1; }
      out[i] = e >= 31 ? sign | 0x7c00 : sign | (e << 10) | (m >>> 13);
    }
  }
  return out;
}

let a = args.seed >>> 0;
const rand = () => { a = (a + 0x6d2b79f5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };

const ts = [], gs = [];
let loff = 0, games = 0;
put("loff.i32", Int32Array.from([0]));
for (const path of args.inputs) {
  const rl = createInterface({ input: createReadStream(path) });
  for await (const line of rl) {
    if (!line.trim()) continue;
    const g = JSON.parse(line);
    if (!g.targets || !g.targets.length) continue;
    games++;
    const want = new Map(g.targets.map((t) => [t.ply, t]));
    const S = engine.newGame(g.deck), game = new cc.Game();
    let drawn = 0;
    const sync = () => { for (const t of bridge.drawsSince(S, drawn)) if (game.phase === 0) game.draw(t); drawn = S.sc[api.SC_DRAW]; };
    sync();
    const samples = [];
    for (let ply = 0; ply < g.moves.length; ply++) {
      const tg = want.get(ply);
      if (tg) {
        const player = game.info().player;
        const sym = args.sym ? Math.floor(rand() * 8) : 0;
        const v = obs.encode(game, sym, 32);
        const legal = game.legalMoves();
        const idx = new Map(Array.from(legal, (m, i) => [m, i]));
        const pi = new Float32Array(legal.length);
        const total = tg.visits.reduce((s, x) => s + x, 0);
        for (let i = 0; i < tg.moves.length; i++) {
          const j = idx.get(tg.moves[i]);
          if (j === undefined) throw new Error(`seed ${g.seed} ply ${ply}: root move not legal`);
          pi[j] = tg.visits[i] / total;
        }
        samples.push({ player, t: v.t, tokens: toHalf(v.tokens), coords: Int16Array.from(v.coords), ntok: v.nTokens[0], glob: toHalf(v.globals), legal: Int32Array.from(v.legalIds), pi });
      }
      const [x, y, ti, vi, piece] = g.moves[ply];
      const jsMove = [api.cellOf(x, y), engine.vbase[ti] + vi, piece === null ? -1 : piece];
      game.apply(bridge.toMove(jsMove));
      engine.applyMove(S, ...jsMove);
      sync();
    }
    game.free();
    const [s0, s1] = g.scores;
    for (const s of samples) {
      const margin = s.player === 0 ? s0 - s1 : s1 - s0;
      put("tokens.f16", s.tokens); put("coords.i16", s.coords); put("ntok.i32", Int32Array.from([s.ntok])); put("glob.f16", s.glob);
      put("legal.i32", s.legal); loff += s.legal.length; put("loff.i32", Int32Array.from([loff]));
      put("pi.f32", s.pi); put("z.f32", Float32Array.from([Math.sign(margin)])); put("margin.f32", Float32Array.from([margin]));
      ts.push(s.t); gs.push(games - 1);
    }
  }
}
for (const fd of Object.values(files)) closeSync(fd);
writeFileSync(`${args.out}/index.json`, JSON.stringify({ n: ts.length, games, t: ts, g: gs, inputs: args.inputs, sym: args.sym }));
console.log(`games ${games} positions ${ts.length} mean t ${(ts.reduce((s, x) => s + x, 0) / Math.max(1, ts.length)).toFixed(1)}`);
