// カルカソンヌのルールエンジンと評価関数付きMCTS（ブラウザ・Node 共用）。
//
// src/carcassonne/fast.py（ルール）・fast_eval.py（特徴量）・fast_mcts.py（探索）を
// そのまま JavaScript に移したもの。配列の並びと関数の分け方も Python 版に合わせてある。
// Python 版との一致は tests/test_play_js.py で確かめる（同じ着手列で得点・合法手・特徴量が一致）。
// 探索は Python 版の既定（fpu なし・評価値順の展開なし・決定化1回）のみ移植している。
//
// 状態は型付き配列の束。盤は 145x145 のグリッド（開始タイルが中央）で、各マスには「置かれた順番+1」
// （0は空）を持つ。断片ノードのIDは `順番*P + 断片index`。Union-Find と集計は根でのみ有効。
// タイル集合（int64 のビット列）は 24 枚ずつ3語の Int32 に分けて持つ。
(function (root) {
  "use strict";

  const G = 145; // グリッド一辺
  const C0 = 72; // 開始タイルの座標オフセット
  const NT = 72; // タイル総数
  const MEEPLES = 7;
  const NF = 38; // 特徴量数（fast_eval.NF）
  const NN_STRUCT = 9216, NN_MAXTOK = 160, NN_REFRESH = 256; // NNUE 風の評価のトークン（nnue.N_STRUCT・MAXTOK）
  // 得点の見込みの段（nnue._val_bucket）
  function nnValBucket(v) {
    return v < 2 ? 0 : v < 4 ? 1 : v < 6 ? 2 : v < 9 ? 3 : v < 13 ? 4 : v < 18 ? 5 : v < 25 ? 6 : 7;
  }
  const HARD = 3; // fast_eval.HARD
  const SC_N = 0, SC_PL = 1, SC_S0 = 2, SC_S1 = 3, SC_SUP0 = 4, SC_OVER = 6, SC_DRAW = 7, SC_CUR = 8, SC_DISC = 9, SC_NFR = 10;
  const SC_LEN = 11;
  const DIRCELL = [1, G, -1, -G]; // N,E,S,W

  function popcnt(x) {
    x = x - ((x >>> 1) & 0x55555555);
    x = (x & 0x33333333) + ((x >>> 2) & 0x33333333);
    return (((x + (x >>> 4)) & 0x0f0f0f0f) * 0x01010101) >>> 24;
  }

  // 乱数（xorshift128。シードから決定的）
  class Rng {
    constructor(seed) { this.seed(seed); }
    seed(seed) {
      let s = (seed >>> 0) ^ 0x9e3779b9;
      const next = () => { s = (s + 0x6d2b79f5) >>> 0; let t = s; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return (t ^ (t >>> 14)) >>> 0; };
      this.a = next() | 1; this.b = next(); this.c = next(); this.d = next();
    }
    u32() {
      let t = this.d;
      const s = this.a;
      this.d = this.c; this.c = this.b; this.b = s;
      t ^= t << 11; t ^= t >>> 8;
      this.a = (t ^ s ^ (s >>> 19)) >>> 0;
      return this.a;
    }
    random() { return this.u32() / 4294967296; }
    randint(lo, hi) { return lo + Math.floor(this.random() * (hi - lo)); } // [lo, hi)
  }

  function makeState(P) {
    const NN = NT * P;
    const parent = new Int16Array(NN);
    for (let i = 0; i < NN; i++) parent[i] = i;
    return {
      grid: new Int16Array(G * G), // 順番+1
      tg: new Int16Array(NT), // 順番 -> 向きの全体ID
      tcell: new Int32Array(NT), // 順番 -> マス
      parent,
      kind: new Int8Array(NN).fill(-1),
      opn: new Int8Array(NN), // 開放端
      pen: new Int8Array(NN), // 盾
      t0: new Int32Array(NN), t1: new Int32Array(NN), t2: new Int32Array(NN), // タイル集合
      meep: new Int8Array(NN * 2), // meep[node*2+player]
      sc: new Int32Array(SC_LEN),
      deck: new Int8Array(NT), // 山札（開始タイルを除く71枚の種別index）
      fr: new Int16Array(NT * 4), // 置けるマスの候補（置いたタイルに隣接する空きマス。見つけた順。件数は sc[SC_NFR]）
      fp: new Int16Array(NT * 4), // fr の各マスの隣の辺の要求（patAt）
    };
  }
  const KEYS = ["grid", "tg", "tcell", "parent", "kind", "opn", "pen", "t0", "t1", "t2", "meep", "sc", "deck", "fr", "fp"];
  const KEYS_NOGRID = KEYS.filter(k => k !== "grid");
  // dst を src と同じ局面にする。盤（145×145）は全体を写さず、置いたタイルのマスだけ消して書き直す
  // （grid が 0 でないのは tcell のマスだけ、という不変条件を使う。grid を書くのは placeTile だけ）
  function copyInto(dst, src) {
    const dg = dst.grid, dt = dst.tcell, st = src.tcell, sn = src.sc[SC_N];
    for (let t = dst.sc[SC_N] - 1; t >= 0; t--) dg[dt[t]] = 0;
    for (let t = 0; t < sn; t++) dg[st[t]] = t + 1;
    for (const k of KEYS_NOGRID) dst[k].set(src[k]);
  }
  // 32ビットの整数を混ぜる（fast_mcts._mix32 と同じ値）。4手目のタイルの抽選に使う
  function mix32(x) {
    x = (x ^ (x >>> 16)) >>> 0;
    x = Math.imul(x, 0x45D9F3B) >>> 0;
    x = (x ^ (x >>> 16)) >>> 0;
    x = Math.imul(x, 0x45D9F3B) >>> 0;
    return (x ^ (x >>> 16)) >>> 0;
  }
  function copyState(S) { const o = {}; for (const k of KEYS) o[k] = S[k].slice(); return o; }

  const nowMs = () => (typeof performance !== "undefined" ? performance.now() : Date.now());
  const EG_TIMEOUT = { egTimeout: true }; // 終盤の読み切りの時間切れ（endgameBest が受け止める）

  function find(parent, x) {
    while (parent[x] !== x) { parent[x] = parent[parent[x]]; x = parent[x]; }
    return x;
  }

  class Engine {
    // data: scripts/build_play_page.py が書き出すテーブル（fast.build_tables と同じ内容）
    constructor(data) {
      const P = data.P;
      this.P = P;
      this.edge = Int8Array.from(data.edge);
      this.npc = Int8Array.from(data.npc);
      this.pkind = Int8Array.from(data.pkind);
      this.psides = Int8Array.from(data.psides);
      this.phalves = Int16Array.from(data.phalves);
      this.ppen = Int8Array.from(data.ppen);
      this.cadj = Int16Array.from(data.cadj);
      this.sidepc = Int8Array.from(data.sidepc);
      this.halfpc = Int8Array.from(data.halfpc);
      this.mpiece = Int8Array.from(data.mpiece);
      this.vbase = Int32Array.from(data.vbase);
      this.nvar = Int32Array.from(data.nvar);
      this.start = data.start;
      this.counts = data.counts;
      const ng = this.npc.length;
      this.gTi = new Int32Array(ng);
      this.gVi = new Int32Array(ng);
      for (let ti = 0; ti < this.vbase.length; ti++) {
        for (let vi = 0; vi < this.nvar[ti]; vi++) { this.gTi[this.vbase[ti] + vi] = ti; this.gVi[this.vbase[ti] + vi] = vi; }
      }
      // 作業用バッファ
      this.outCell = new Int32Array((G * G) >> 2);
      this.outG = new Int16Array((G * G) >> 2);
      this.free = new Int32Array(16);
      this.req = new Int8Array(4);
      this.pts = new Int32Array(NT * P);
      this.pairC = new Int32Array(NT * P);
      this.pairF = new Int32Array(NT * P);
      this.done = new Int32Array(P);
      this.mf = new Int32Array(NT * P);
      this.fpc = new Int32Array(NT * P);
      this.fpf = new Int32Array(NT * P);
      this.cnt = new Int32Array(this.nvar.length);
      // 隣の辺の要求（各辺 -1/0/1/2 → 4進4桁）ごとに、どれかの向きで合うタイル種別のビット集合（nFit の高速化）
      this.fitMask = new Int32Array(256);
      // varMask[ti*256+pat]: その要求に合う向き vi のビット集合（genPlacements の高速化）
      this.varMask = new Int32Array(this.nvar.length * 256);
      const rq = [0, 0, 0, 0];
      for (let pat = 0; pat < 256; pat++) {
        for (let d = 0; d < 4; d++) rq[d] = ((pat >> (2 * d)) & 3) - 1;
        let m = 0;
        for (let ti = 0; ti < this.nvar.length; ti++) {
          for (let vi = 0; vi < this.nvar[ti]; vi++) {
            const g = this.vbase[ti] + vi;
            let ok = true;
            for (let d = 0; d < 4; d++) if (rq[d] >= 0 && rq[d] !== this.edge[g * 4 + d]) { ok = false; break; }
            if (ok) { m |= 1 << ti; this.varMask[ti * 256 + pat] |= 1 << vi; }
          }
        }
        this.fitMask[pat] = m;
      }
      this.rng = new Rng(0);
    }

    // ---- 盤面 ------------------------------------------------------------

    union(S, a, b) {
      const parent = S.parent;
      const ra = find(parent, a), rb = find(parent, b);
      if (ra === rb) return ra;
      parent[rb] = ra;
      S.opn[ra] += S.opn[rb];
      S.pen[ra] += S.pen[rb];
      S.t0[ra] |= S.t0[rb]; S.t1[ra] |= S.t1[rb]; S.t2[ra] |= S.t2[rb];
      S.meep[ra * 2] += S.meep[rb * 2];
      S.meep[ra * 2 + 1] += S.meep[rb * 2 + 1];
      return ra;
    }

    ntiles(S, r) { return popcnt(S.t0[r]) + popcnt(S.t1[r]) + popcnt(S.t2[r]); }

    // 置いたマスを候補から外し、新しく隣接した空きマスを末尾に足す。タイルの置き順・辺の順に初めて
    // 隣接した順になるので、置いたタイルを順に見ていく列挙（fast.gen_placements）と同じ順番になる
    updateFrontier(S, cell) {
      const fr = S.fr, fp = S.fp, sc = S.sc, grid = S.grid;
      let n = sc[SC_NFR], j = 0;
      for (let i = 0; i < n; i++) {
        const c = fr[i];
        if (c === cell) continue;
        const dc = c - cell;
        fr[j] = c;
        fp[j] = dc === 1 || dc === -1 || dc === G || dc === -G ? this.patAt(S, c) : fp[i];
        j++;
      }
      n = j;
      for (let s = 0; s < 4; s++) {
        const c = cell + DIRCELL[s];
        if (grid[c] !== 0) continue;
        let seen = false; // 置いたマス以外のタイルに既に隣接していれば候補に入っている
        for (let d = 0; d < 4; d++) {
          const c2 = c + DIRCELL[d];
          if (c2 !== cell && grid[c2] !== 0) { seen = true; break; }
        }
        if (!seen) { fr[n] = c; fp[n] = this.patAt(S, c); n++; }
      }
      sc[SC_NFR] = n;
    }

    // 空きマス cell の4辺の要求（隣のタイルの辺 0/1/2、なければ -1）を 4進4桁（各桁 +1）にした値
    patAt(S, cell) {
      const grid = S.grid, tg = S.tg, edge = this.edge;
      let pat = 0;
      for (let d = 0; d < 4; d++) {
        const nt = grid[cell + DIRCELL[d]] - 1;
        if (nt >= 0) pat |= (edge[tg[nt] * 4 + (d + 2) % 4] + 1) << (2 * d);
      }
      return pat;
    }

    placeTile(S, cell, g) {
      const P = this.P, sc = S.sc, parent = S.parent;
      const t = sc[SC_N];
      sc[SC_N] = t + 1;
      S.grid[cell] = t + 1;
      S.tg[t] = g;
      S.tcell[t] = cell;
      this.updateFrontier(S, cell);
      const base = t * P;
      for (let i = 0; i < this.npc[g]; i++) {
        const n = base + i, k = this.pkind[g * P + i];
        parent[n] = n;
        S.kind[n] = k;
        S.meep[n * 2] = 0; S.meep[n * 2 + 1] = 0;
        S.pen[n] = 0; S.t0[n] = 0; S.t1[n] = 0; S.t2[n] = 0; S.opn[n] = 0;
        if (k <= 1) {
          S.opn[n] = popcnt(this.psides[g * P + i]);
          const bit = 1 << (t % 24);
          if (t < 24) S.t0[n] = bit; else if (t < 48) S.t1[n] = bit; else S.t2[n] = bit;
          S.pen[n] = this.ppen[g * P + i];
        }
      }
      for (let s = 0; s < 4; s++) {
        const nt = S.grid[cell + DIRCELL[s]] - 1;
        if (nt < 0) continue;
        const ng = S.tg[nt], nbase = nt * P, os = (s + 2) % 4;
        const a = this.sidepc[g * 4 + s], b = this.sidepc[ng * 4 + os];
        if (a >= 0 && b >= 0) {
          const ra = find(parent, base + a), rb = find(parent, nbase + b);
          if (ra === rb) S.opn[ra] -= 2;
          else S.opn[this.union(S, ra, rb)] -= 2;
        }
        for (let h = 0; h < 2; h++) {
          const fa = this.halfpc[g * 8 + s * 2 + h], fb = this.halfpc[ng * 8 + os * 2 + 1 - h];
          if (fa >= 0 && fb >= 0) this.union(S, base + fa, nbase + fb);
        }
      }
    }

    reqAt(S, cell, out) {
      for (let s = 0; s < 4; s++) {
        const nt = S.grid[cell + DIRCELL[s]] - 1;
        out[s] = nt < 0 ? -1 : this.edge[S.tg[nt] * 4 + (s + 2) % 4];
      }
    }

    // タイル種別 ti の合法配置を outCell/outG に列挙して件数を返す
    genPlacements(S, ti, limitFirst) {
      const fr = S.fr, fp = S.fp;
      const nfr = S.sc[SC_NFR], vb = this.vbase[ti], vm = this.varMask, mb = ti * 256;
      let k = 0;
      for (let i = 0; i < nfr; i++) {
        let m = vm[mb + fp[i]];
        if (m === 0) continue;
        const c = fr[i];
        for (let vi = 0; m !== 0; vi++, m >>>= 1) {
          if (!(m & 1)) continue;
          this.outCell[k] = c; this.outG[k] = vb + vi; k++;
          if (limitFirst) return k;
        }
      }
      return k;
    }

    // cell に向き g で置いたとき、草原の断片 pi がじかに繋がる隣の草原の根（重複あり）
    fieldRoots(S, cell, g, pi) {
      const P = this.P, grid = S.grid, tg = S.tg, parent = S.parent, out = [];
      const halves = this.phalves[g * P + pi];
      for (let hh = 0; hh < 8; hh++) {
        if (!((halves >> hh) & 1)) continue;
        const s = hh >> 1, h = hh & 1;
        const nt = grid[cell + DIRCELL[s]] - 1;
        if (nt < 0) continue;
        const fp = this.halfpc[tg[nt] * 8 + ((s + 2) % 4) * 2 + 1 - h];
        if (fp >= 0) out.push(find(parent, nt * P + fp));
      }
      return out;
    }

    // cell に向き g で置いたとき、草原の断片 pi がじかに繋がる隣の草原にミープルがいなければ true
    fieldTouchFree(S, cell, g, pi) {
      const P = this.P, grid = S.grid, tg = S.tg, parent = S.parent, meep = S.meep;
      const halves = this.phalves[g * P + pi];
      for (let hh = 0; hh < 8; hh++) {
        if (!((halves >> hh) & 1)) continue;
        const s = hh >> 1, h = hh & 1;
        const nt = grid[cell + DIRCELL[s]] - 1;
        if (nt < 0) continue;
        const fp = this.halfpc[tg[nt] * 8 + ((s + 2) % 4) * 2 + 1 - h];
        if (fp >= 0) {
          const r = find(parent, nt * P + fp);
          if (meep[r * 2] + meep[r * 2 + 1] > 0) return false;
        }
      }
      return true;
    }

    // 草原の断片 pi と、置いた後に盤を回り込んで1つに繋がる同じタイルの草原の、どの隣にもミープルがいなければ true。
    // 同じタイルの2つの草原は、隣の同じ草原に接していれば繋がる（3つ目を挟んだ連鎖も含む）
    joinedFieldsFree(S, cell, g, pi) {
      const P = this.P, n = this.npc[g], meep = S.meep, roots = [];
      for (let q = 0; q < n; q++) roots.push(this.pkind[g * P + q] === 2 ? this.fieldRoots(S, cell, g, q) : []);
      let group = 1 << pi;
      for (let grown = true; grown;) {
        grown = false;
        for (let q = 0; q < n; q++) {
          if ((group >> q) & 1) continue;
          let shared = false;
          for (let a = 0; a < n && !shared; a++) shared = ((group >> a) & 1) === 1 && roots[a].some(r => roots[q].includes(r));
          if (shared) { group |= 1 << q; grown = true; }
        }
      }
      for (let q = 0; q < n; q++) {
        if ((group >> q) & 1) for (const r of roots[q]) if (meep[r * 2] + meep[r * 2 + 1] > 0) return false;
      }
      return true;
    }

    // cell に向き g で置いた後、断片 pi が属する特徴に既にミープルがいなければ true（docs/RULES.md「手番」3）
    pieceFree(S, cell, g, pi) {
      const P = this.P, grid = S.grid, tg = S.tg, parent = S.parent, meep = S.meep;
      const k = this.pkind[g * P + pi];
      if (k === 3) return true;
      if (k <= 1) {
        const sides = this.psides[g * P + pi];
        for (let s = 0; s < 4; s++) {
          if (!((sides >> s) & 1)) continue;
          const nt = grid[cell + DIRCELL[s]] - 1;
          if (nt < 0) continue;
          const r = find(parent, nt * P + this.sidepc[tg[nt] * 4 + (s + 2) % 4]);
          if (meep[r * 2] + meep[r * 2 + 1] > 0) return false;
        }
        return true;
      }
      if (!this.fieldTouchFree(S, cell, g, pi)) return false;
      // 同じタイルの別の草原が、ミープルのいる草原に接しているときだけ、盤を回り込んで繋がるかを調べる（稀）。
      // 都市と道では起きない（tests/test_joined_fields.py がタイル定義から確かめる）
      for (let q = 0; q < this.npc[g]; q++) {
        if (q !== pi && this.pkind[g * P + q] === 2 && !this.fieldTouchFree(S, cell, g, q)) return this.joinedFieldsFree(S, cell, g, pi);
      }
      return true;
    }

    // ---- 得点 ------------------------------------------------------------

    award(S, r, points) {
      const sc = S.sc, meep = S.meep;
      const m0 = meep[r * 2], m1 = meep[r * 2 + 1], top = Math.max(m0, m1);
      if (top > 0) {
        if (m0 === top) sc[SC_S0] += points;
        if (m1 === top) sc[SC_S0 + 1] += points;
      }
      sc[SC_SUP0] += m0;
      sc[SC_SUP0 + 1] += m1;
      meep[r * 2] = 0;
      meep[r * 2 + 1] = 0;
    }

    surrounded(S, cell) {
      for (let dx = -1; dx <= 1; dx++) {
        for (let dy = -1; dy <= 1; dy++) {
          if ((dx || dy) && S.grid[cell + dx * G + dy] === 0) return false;
        }
      }
      return true;
    }

    scoreAfterPlacement(S, cell, g) {
      const P = this.P, parent = S.parent, done = this.done;
      const t = S.grid[cell] - 1, base = t * P;
      let nd = 0;
      for (let i = 0; i < this.npc[g]; i++) {
        const k = this.pkind[g * P + i];
        if (k > 1) continue;
        const r = find(parent, base + i);
        if (S.opn[r] !== 0) continue;
        let seen = false;
        for (let j = 0; j < nd; j++) if (done[j] === r) seen = true;
        if (seen) continue;
        done[nd++] = r;
        const n = this.ntiles(S, r);
        this.award(S, r, k === 0 ? 2 * (n + S.pen[r]) : n);
      }
      for (let dx = -1; dx <= 1; dx++) {
        for (let dy = -1; dy <= 1; dy++) {
          const c = cell + dx * G + dy, nt = S.grid[c] - 1;
          if (nt < 0) continue;
          const mp = this.mpiece[S.tg[nt]];
          if (mp < 0) continue;
          const r = find(parent, nt * P + mp);
          if (S.meep[r * 2] + S.meep[r * 2 + 1] > 0 && this.surrounded(S, c)) this.award(S, r, 9);
        }
      }
    }

    // 今終局した場合の各根の得点を pts[root] に書く（ミープルのいる特徴のみ。状態は変更しない）
    endPoints(S, pts) {
      const P = this.P, parent = S.parent, meep = S.meep, nPlaced = S.sc[SC_N];
      pts.fill(0);
      for (let t = 0; t < nPlaced; t++) {
        const g = S.tg[t];
        for (let i = 0; i < this.npc[g]; i++) {
          const r = find(parent, t * P + i);
          if (meep[r * 2] + meep[r * 2 + 1] === 0) continue;
          const k = this.pkind[g * P + i];
          if (k === 0) pts[r] = this.ntiles(S, r) + S.pen[r];
          else if (k === 1) pts[r] = this.ntiles(S, r);
          else if (k === 3) {
            let around = 0;
            const c = S.tcell[t];
            for (let dx = -1; dx <= 1; dx++) {
              for (let dy = -1; dy <= 1; dy++) if ((dx || dy) && S.grid[c + dx * G + dy] !== 0) around++;
            }
            pts[r] = 1 + around;
          }
        }
      }
      // 農民: 隣接する完成都市（別々の根）の数 × 3
      const pairC = this.pairC, pairF = this.pairF;
      let npairs = 0;
      for (let t = 0; t < nPlaced; t++) {
        const g = S.tg[t];
        for (let i = 0; i < this.npc[g]; i++) {
          if (this.pkind[g * P + i] !== 0) continue;
          const cr = find(parent, t * P + i);
          if (S.opn[cr] !== 0) continue;
          const adj = this.cadj[g * P + i];
          for (let j = 0; j < this.npc[g]; j++) {
            if (!((adj >> j) & 1)) continue;
            const fr = find(parent, t * P + j);
            if (meep[fr * 2] + meep[fr * 2 + 1] === 0) continue;
            let dup = false;
            for (let q = 0; q < npairs; q++) if (pairC[q] === cr && pairF[q] === fr) { dup = true; break; }
            if (!dup) { pairC[npairs] = cr; pairF[npairs] = fr; npairs++; pts[fr] += 3; }
          }
        }
      }
    }

    finish(S) {
      const P = this.P, sc = S.sc, pts = this.pts, parent = S.parent, meep = S.meep;
      sc[SC_OVER] = 1;
      this.endPoints(S, pts);
      for (let t = 0; t < sc[SC_N]; t++) {
        for (let i = 0; i < this.npc[S.tg[t]]; i++) {
          const n = t * P + i;
          if (find(parent, n) === n && meep[n * 2] + meep[n * 2 + 1] > 0) this.award(S, n, pts[n]);
        }
      }
    }

    // 今終局した場合の得点 [s0, s1]。状態は変更しない
    projected(S) {
      const P = this.P, sc = S.sc, pts = this.pts, parent = S.parent, meep = S.meep;
      let s0 = sc[SC_S0], s1 = sc[SC_S0 + 1];
      if (sc[SC_OVER] === 1) return [s0, s1];
      this.endPoints(S, pts);
      for (let t = 0; t < sc[SC_N]; t++) {
        for (let i = 0; i < this.npc[S.tg[t]]; i++) {
          const n = t * P + i;
          if (find(parent, n) !== n) continue;
          const m0 = meep[n * 2], m1 = meep[n * 2 + 1], top = Math.max(m0, m1);
          if (top > 0) {
            if (m0 === top) s0 += pts[n];
            if (m1 === top) s1 += pts[n];
          }
        }
      }
      return [s0, s1];
    }

    // ---- 進行 ------------------------------------------------------------

    // 置ける次のタイルを引く（置けないものは捨てる）。山札切れなら終局処理
    draw(S) {
      const sc = S.sc;
      while (sc[SC_DRAW] < NT - 1) {
        const ti = S.deck[sc[SC_DRAW]];
        sc[SC_DRAW]++;
        if (this.genPlacements(S, ti, true) > 0) { sc[SC_CUR] = ti; return; }
        sc[SC_DISC]++;
      }
      sc[SC_CUR] = -1;
      this.finish(S);
    }

    // 配置＋ミープルを適用する（合法性は呼び出し側が保証）
    applyMove(S, cell, g, piece) {
      const sc = S.sc, player = sc[SC_PL];
      this.placeTile(S, cell, g);
      if (piece >= 0) {
        const r = find(S.parent, (S.grid[cell] - 1) * this.P + piece);
        S.meep[r * 2 + player]++;
        sc[SC_SUP0 + player]--;
      }
      this.scoreAfterPlacement(S, cell, g);
      sc[SC_PL] = 1 - player;
      this.draw(S);
    }

    // 山札（開始タイルを除く71枚の種別index）から初期状態を作る
    newGame(deck) {
      const S = makeState(this.P);
      S.sc[SC_SUP0] = MEEPLES;
      S.sc[SC_SUP0 + 1] = MEEPLES;
      for (let i = 0; i < NT - 1; i++) S.deck[i] = deck[i];
      this.placeTile(S, C0 * G + C0, this.vbase[this.start]);
      this.draw(S);
      return S;
    }

    // シードから山札を作る（Python 版の State.new_game とは並びが異なる）
    shuffledDeck(seed) {
      const deck = [];
      this.counts.forEach((c, ti) => { for (let k = 0; k < c - (ti === this.start ? 1 : 0); k++) deck.push(ti); });
      const rng = new Rng(seed);
      for (let i = deck.length - 1; i > 0; i--) {
        const j = rng.randint(0, i + 1);
        [deck[i], deck[j]] = [deck[j], deck[i]];
      }
      return deck;
    }

    // ロールアウト用: 配置は一様、ミープルは確率 meepleProb で置ける断片から一様
    randomMove(S, meepleProb) {
      const sc = S.sc, rng = this.rng;
      const k = this.genPlacements(S, sc[SC_CUR], false);
      const j = rng.randint(0, k);
      const cell = this.outCell[j], g = this.outG[j];
      let piece = -1;
      if (sc[SC_SUP0 + sc[SC_PL]] > 0 && rng.random() < meepleProb) {
        let nf = 0;
        for (let pi = 0; pi < this.npc[g]; pi++) if (this.pieceFree(S, cell, g, pi)) this.free[nf++] = pi;
        if (nf > 0) piece = this.free[rng.randint(0, nf)];
      }
      return [cell, g, piece];
    }

    // S を破壊的に進める。maxSteps<0 で終局まで。戻り値は（予測）得点 [s0, s1]。rec があれば着手を記録する
    // noResult なら途中で止めたときの得点を計算しない（戻り値は null。探索の葉で評価関数を使う場合）
    rollout(S, meepleProb, maxSteps, rec, noResult) {
      const sc = S.sc;
      let steps = 0;
      while (sc[SC_OVER] === 0) {
        if (maxSteps >= 0 && steps >= maxSteps) return noResult ? null : this.projected(S);
        const [cell, g, piece] = this.randomMove(S, meepleProb);
        if (rec) rec.push([cell, g, piece]);
        this.applyMove(S, cell, g, piece);
        steps++;
      }
      return [sc[SC_S0], sc[SC_S0 + 1]];
    }

    // ---- 評価関数（fast_eval.features） -----------------------------------

    // 空きマス cell に置ける残りタイルの枚数（fast_eval.n_fit）
    nFit(S, cell, cnt) {
      let m = this.fitMask[this.patAt(S, cell)], n = 0;
      for (let ti = 0; m !== 0; ti++, m >>>= 1) if (m & 1) n += cnt[ti];
      return n;
    }

    // 未完成の都市とミープルのいる未完成の道・修道院の根ごとに、隣の空きマスに合う残りタイル枚数の最小値（fast_eval.min_fit）
    minFit(S, out) {
      const P = this.P, sc = S.sc, grid = S.grid, parent = S.parent, meep = S.meep, cnt = this.cnt;
      cnt.fill(0);
      for (let i = sc[SC_DRAW]; i < NT - 1; i++) cnt[S.deck[i]]++;
      if (sc[SC_CUR] >= 0 && sc[SC_OVER] === 0) cnt[sc[SC_CUR]]++;
      out.fill(1 << 20);
      for (let t = 0; t < sc[SC_N]; t++) {
        const g = S.tg[t], c0 = S.tcell[t];
        for (let s = 0; s < 4; s++) {
          const c = c0 + DIRCELL[s];
          if (grid[c] !== 0) continue;
          const a = this.sidepc[g * 4 + s];
          if (a < 0) continue;
          const r = find(parent, t * P + a);
          if (S.kind[r] === 0 || meep[r * 2] + meep[r * 2 + 1] > 0) out[r] = Math.min(out[r], this.nFit(S, c, cnt));
        }
        const mp = this.mpiece[g];
        if (mp >= 0) {
          const r = find(parent, t * P + mp);
          if (meep[r * 2] + meep[r * 2 + 1] > 0) {
            for (let dx = -1; dx <= 1; dx++) {
              for (let dy = -1; dy <= 1; dy++) {
                const c = c0 + dx * G + dy;
                if (grid[c] === 0) out[r] = Math.min(out[r], this.nFit(S, c, cnt));
              }
            }
          }
        }
      }
    }

    // 自分が最多の草原に隣接する、未完成だが完成可能な都市の数×3（相手の分を引く。fast_eval.field_open_cities）
    fieldOpenCities(S, me, mf) {
      const P = this.P, parent = S.parent, meep = S.meep, pc = this.fpc, pf = this.fpf;
      let np = 0, v = 0;
      for (let t = 0; t < S.sc[SC_N]; t++) {
        const g = S.tg[t];
        for (let i = 0; i < this.npc[g]; i++) {
          if (this.pkind[g * P + i] !== 0) continue;
          const cr = find(parent, t * P + i);
          if (S.opn[cr] === 0 || mf[cr] === 0) continue;
          for (let j = 0; j < this.npc[g]; j++) {
            if (!((this.cadj[g * P + i] >> j) & 1)) continue;
            const fr = find(parent, t * P + j);
            const m0 = meep[fr * 2], m1 = meep[fr * 2 + 1];
            if (m0 + m1 === 0) continue;
            let dup = false;
            for (let q = 0; q < np; q++) if (pc[q] === cr && pf[q] === fr) { dup = true; break; }
            if (dup) continue;
            pc[np] = cr; pf[np] = fr; np++;
            const top = Math.max(m0, m1), mine = me === 0 ? m0 : m1, theirs = me === 0 ? m1 : m0;
            if (mine === top) v += 3;
            if (theirs === top) v -= 3;
          }
        }
      }
      return v;
    }

    features(S, me, out) {
      this.endPoints(S, this.pts);
      this.minFit(S, this.mf);
      this.featuresFrom(S, me, out);
    }

    // 両方の手番から見た特徴量（共通部分の endPoints・minFit は1回だけ計算する）
    featuresBoth(S, out0, out1) {
      this.endPoints(S, this.pts);
      this.minFit(S, this.mf);
      this.featuresFrom(S, 0, out0);
      this.featuresFrom(S, 1, out1);
    }

    // features の本体（this.pts と this.mf は計算済み）
    featuresFrom(S, me, out) {
      const P = this.P, sc = S.sc, pts = this.pts, parent = S.parent, meep = S.meep, mf = this.mf;
      out.fill(0);
      const sign0 = me === 0 ? 1 : -1;
      out[0] = sign0 * (sc[SC_S0] - sc[SC_S0 + 1]);
      out[34] = this.fieldOpenCities(S, me, mf);
      for (let t = 0; t < sc[SC_N]; t++) {
        for (let i = 0; i < this.npc[S.tg[t]]; i++) {
          const n = t * P + i;
          if (find(parent, n) !== n) continue;
          const m0 = meep[n * 2], m1 = meep[n * 2 + 1];
          if (m0 + m1 === 0) continue;
          const k = S.kind[n], top = Math.max(m0, m1), v = pts[n];
          const mine = me === 0 ? m0 : m1, theirs = me === 0 ? m1 : m0;
          if (mine === top) { out[1] += v; out[2 + k] += v; }
          if (theirs === top) { out[1] -= v; out[2 + k] -= v; }
          out[6 + k] += mine - theirs;
          if (k <= 1) {
            if (mine === top) out[14 + 2 * k] += S.opn[n];
            if (theirs === top) out[15 + 2 * k] += S.opn[n];
          }
          if (mine === top) out[18] += 1;
          if (theirs === top) out[19] += 1;
          if (k === 0 && S.opn[n] > 0) {
            const b = v / S.opn[n];
            if (mine === top) out[22] += b;
            if (theirs === top) out[22] -= b;
            const q = mf[n] === 0 ? 31 : (mf[n] <= HARD ? 32 : -1);
            if (q >= 0) {
              if (mine === top) out[q] += b;
              if (theirs === top) out[q] -= b;
            }
          }
          if (k !== 2) {
            out[24] += mine; out[25] += theirs;
            if (mf[n] === 0) { out[29] += mine; out[30] += theirs; }
          }
          if (k === 3) {
            const room = 9 - v;
            if (mine === top) out[28] += room;
            if (theirs === top) out[28] -= room;
          }
        }
      }
      const mysup = sc[SC_SUP0 + me], thsup = sc[SC_SUP0 + 1 - me];
      out[10] = mysup - thsup;
      const rem = (NT - 1 - sc[SC_DRAW]) / 71;
      out[11] = rem;
      out[13] = 1;
      out[20] = rem * rem;
      out[21] = mysup / 7;
      out[1] += out[0];
      out[12] = out[1] * rem;
      out[23] = out[10] * rem;
      out[24] *= 1 - rem;
      out[25] *= 1 - rem;
      out[26] = out[4] * rem;
      out[27] = out[2] * rem;
      out[28] *= rem;
      out[33] = (out[29] - out[30]) * rem;
      out[35] = out[34] * rem;
      // 手持ちミープルの不足（2個を切った分。相手の分を引く）
      out[36] = Math.max(0, 2 - mysup) - Math.max(0, 2 - thsup);
      out[37] = out[36] * rem;
    }

    // 葉の評価（me 視点）。this.nn があれば NNUE 風、無ければ線形
    value(S, me, w, fbuf) {
      if (this.nn) return this.nnueValue(S, me, w, fbuf);
      this.features(S, me, fbuf);
      let v = 0;
      for (let q = 0; q < NF; q++) v += w[q] * fbuf[q];
      return v;
    }

    // ---- NNUE 風の評価（src/carcassonne/nnue.py と同じ計算） ----------------
    // 未完成の特徴ごとのトークン（nnue.tokens_with）。this.pts・this.mf は計算済み
    nnTokens(S, me, out) {
      const P = this.P, sc = S.sc, parent = S.parent, meep = S.meep, pts = this.pts, mf = this.mf;
      const left = NT - 1 - sc[SC_DRAW];
      const ph = left >= 54 ? 0 : left >= 36 ? 1 : left >= 18 ? 2 : 3;
      let n = 0;
      for (let t = 0; t < sc[SC_N]; t++) {
        for (let i = 0; i < this.npc[S.tg[t]]; i++) {
          const nd = t * P + i;
          if (find(parent, nd) !== nd) continue;
          const k = S.kind[nd], m0 = meep[nd * 2], m1 = meep[nd * 2 + 1];
          if (k <= 1 && S.opn[nd] === 0) continue;
          let own, v;
          if (m0 + m1 === 0) {
            if (k !== 0) continue;
            own = 0;
            v = this.ntiles(S, nd) + S.pen[nd];
          } else {
            const mine = me === 0 ? m0 : m1, theirs = me === 0 ? m1 : m0;
            v = pts[nd];
            own = mine === theirs ? 3 : mine > theirs ? (theirs === 0 ? 1 : 4) : (mine === 0 ? 2 : 5);
          }
          const ob = k <= 1 ? Math.min(S.opn[nd], 4) - 1 : 0;
          const fb = k === 2 ? 2 : mf[nd] === 0 ? 0 : mf[nd] <= 3 ? 1 : 2;
          if (n < NN_MAXTOK - 2) out[n++] = ((((k * 6 + own) * 8 + nnValBucket(v)) * 4 + ob) * 3 + fb) * 4 + ph;
        }
      }
      const mys = Math.min(sc[SC_SUP0 + me], 7), ths = Math.min(sc[SC_SUP0 + 1 - me], 7);
      out[n] = NN_STRUCT + mys * 4 + ph;
      out[n + 1] = NN_STRUCT + 32 + ths * 4 + ph;
      return n + 2;
    }

    // 両視点のトークンを1回のなめで（視点1は持ち主の番号を入れ替えるだけ: 自分だけ↔相手だけ、自分が最多↔相手が最多）。
    // nnTokens(S, 0, out0)・nnTokens(S, 1, out1) と同じ並び。トークン数（両視点で同じ）を返す
    nnTokensBoth(S, out0, out1) {
      const P = this.P, sc = S.sc, parent = S.parent, meep = S.meep, pts = this.pts, mf = this.mf;
      const left = NT - 1 - sc[SC_DRAW];
      const ph = left >= 54 ? 0 : left >= 36 ? 1 : left >= 18 ? 2 : 3;
      let n = 0;
      for (let t = 0; t < sc[SC_N]; t++) {
        for (let i = 0; i < this.npc[S.tg[t]]; i++) {
          const nd = t * P + i;
          if (find(parent, nd) !== nd) continue;
          const k = S.kind[nd], m0 = meep[nd * 2], m1 = meep[nd * 2 + 1];
          if (k <= 1 && S.opn[nd] === 0) continue;
          let o0, o1, v;
          if (m0 + m1 === 0) {
            if (k !== 0) continue;
            o0 = o1 = 0;
            v = this.ntiles(S, nd) + S.pen[nd];
          } else {
            v = pts[nd];
            if (m0 === m1) o0 = o1 = 3;
            else if (m0 > m1) { o0 = m1 === 0 ? 1 : 4; o1 = m1 === 0 ? 2 : 5; }
            else { o0 = m0 === 0 ? 2 : 5; o1 = m0 === 0 ? 1 : 4; }
          }
          if (n >= NN_MAXTOK - 2) continue;
          const ob = k <= 1 ? Math.min(S.opn[nd], 4) - 1 : 0;
          const fb = k === 2 ? 2 : mf[nd] === 0 ? 0 : mf[nd] <= 3 ? 1 : 2;
          const rest = ((nnValBucket(v) * 4 + ob) * 3 + fb) * 4 + ph;
          out0[n] = (k * 6 + o0) * 384 + rest;
          out1[n] = (k * 6 + o1) * 384 + rest;
          n++;
        }
      }
      const s0 = Math.min(sc[SC_SUP0], 7), s1 = Math.min(sc[SC_SUP0 + 1], 7);
      out0[n] = NN_STRUCT + s0 * 4 + ph; out0[n + 1] = NN_STRUCT + 32 + s1 * 4 + ph;
      out1[n] = NN_STRUCT + s1 * 4 + ph; out1[n + 1] = NN_STRUCT + 32 + s0 * 4 + ph;
      return n + 2;
    }

    nnAcc(nn, tok, n, a) {
      const H = nn.H, E = nn.E, b0 = nn.b0;
      for (let i = 0; i < H; i++) a[i] = b0[i];
      for (let q = 0; q < n; q++) {
        const base = tok[q] * H;
        for (let i = 0; i < H; i++) a[i] += E[base + i];
      }
    }

    // 差分更新（nnue._acc_side）: 直前に評価した局面の視点 side のトークンとアキュムレータを覚えておき、
    // 増えた・消えたトークンの埋め込みだけを足し引きする。NN_REFRESH 回ごとに数え直す（丸め誤差をためない）
    nnAccSide(nn, tok, n, side, a) {
      let c = this.nnCache;
      if (!c || c.nn !== nn) {
        c = this.nnCache = { nn, count: 0, n: [0, 0], toks: [new Int32Array(NN_MAXTOK), new Int32Array(NN_MAXTOK)], acc: [new Float64Array(nn.H), new Float64Array(nn.H)], mark: new Float64Array(nn.nt || NN_STRUCT + 64) };
      }
      const H = nn.H, E = nn.E, pt = c.toks[side], pa = c.acc[side], mark = c.mark;
      if (side === 0) c.count++;
      if (c.count <= 1 || c.count > NN_REFRESH) {
        if (side === 1) c.count = 1;
        this.nnAcc(nn, tok, n, a);
      } else {
        const np = c.n[side];
        for (let q = 0; q < np; q++) mark[pt[q]] += 1;
        for (let q = 0; q < n; q++) mark[tok[q]] -= 1;
        for (let i = 0; i < H; i++) a[i] = pa[i];
        for (let q = 0; q < np; q++) {
          const t = pt[q], m = mark[t];
          if (m !== 0) { const b = t * H; for (let i = 0; i < H; i++) a[i] -= m * E[b + i]; mark[t] = 0; }
        }
        for (let q = 0; q < n; q++) {
          const t = tok[q], m = mark[t];
          if (m !== 0) { const b = t * H; for (let i = 0; i < H; i++) a[i] -= m * E[b + i]; mark[t] = 0; }
        }
      }
      c.n[side] = n;
      for (let q = 0; q < n; q++) pt[q] = tok[q];
      for (let i = 0; i < H; i++) pa[i] = a[i];
    }

    // g(x, y) = w2 · crelu(W1 · crelu([x, y]) + b1) + b2（nnue._head。0 になる入力は飛ばし、W1 は行の順に読む）
    nnHead(nn, ax, ay) {
      const H = nn.H, H2 = nn.H2, W1 = nn.W1;
      if (!this.nnZ || this.nnZ.length !== H2) this.nnZ = new Float64Array(H2);
      const z = this.nnZ;
      const b1 = nn.b1;
      for (let j = 0; j < H2; j++) z[j] = b1[j];
      for (let i = 0; i < H; i++) {
        let x = ax[i];
        if (x > 0) {
          if (x > 1) x = 1;
          const o = i * H2;
          for (let j = 0; j < H2; j++) z[j] += x * W1[o + j];
        }
        let y = ay[i];
        if (y > 0) {
          if (y > 1) y = 1;
          const o = (H + i) * H2;
          for (let j = 0; j < H2; j++) z[j] += y * W1[o + j];
        }
      }
      let v = nn.b2;
      const w2 = nn.w2;
      for (let j = 0; j < H2; j++) {
        const q = z[j];
        if (q > 0) v += (q > 1 ? 1 : q) * w2[j];
      }
      return v;
    }

    // nnue.nnue_value: 線形の評価（w）＋ g(自分, 相手) − g(相手, 自分)
    nnueValue(S, me, w, fbuf) {
      const nn = this.nn;
      if (!this.nnTok || this.nnA.length !== nn.H) { this.nnTok = new Int32Array(NN_MAXTOK); this.nnTok1 = new Int32Array(NN_MAXTOK); this.nnA = new Float64Array(nn.H); this.nnB = new Float64Array(nn.H); }
      this.endPoints(S, this.pts);
      this.minFit(S, this.mf);
      this.featuresFrom(S, me, fbuf);
      let v = 0;
      for (let q = 0; q < NF; q++) v += w[q] * fbuf[q];
      // アキュムレータは視点0・1の順に（差分更新の覚えは視点ごと。nnue.nnue_value と同じ）
      const n = this.nnTokensBoth(S, this.nnTok, this.nnTok1);
      this.nnAccSide(nn, this.nnTok, n, 0, me === 0 ? this.nnA : this.nnB);
      this.nnAccSide(nn, this.nnTok1, n, 1, me === 0 ? this.nnB : this.nnA);
      return v + this.nnHead(nn, this.nnA, this.nnB) - this.nnHead(nn, this.nnB, this.nnA);
    }

    // 両方の視点の評価（nnue.evaluate_both。網の補正は視点で符号が反転するので1回で済ませる）
    nnueBoth(S, w, fbuf) {
      const nn = this.nn;
      if (!this.nnTok || this.nnA.length !== nn.H) { this.nnTok = new Int32Array(NN_MAXTOK); this.nnTok1 = new Int32Array(NN_MAXTOK); this.nnA = new Float64Array(nn.H); this.nnB = new Float64Array(nn.H); }
      this.endPoints(S, this.pts);
      this.minFit(S, this.mf);
      let l0 = 0, l1 = 0;
      this.featuresFrom(S, 0, fbuf);
      for (let q = 0; q < NF; q++) l0 += w[q] * fbuf[q];
      this.featuresFrom(S, 1, fbuf);
      for (let q = 0; q < NF; q++) l1 += w[q] * fbuf[q];
      const n = this.nnTokensBoth(S, this.nnTok, this.nnTok1);
      this.nnAccSide(nn, this.nnTok, n, 0, this.nnA);
      this.nnAccSide(nn, this.nnTok1, n, 1, this.nnB);
      const d = this.nnHead(nn, this.nnA, this.nnB) - this.nnHead(nn, this.nnB, this.nnA);
      return [l0 + d, l1 - d];
    }

    // ---- 探索（fast_mcts.run_tree / search_stats / search） ------------------

    // 根局面 S から決定化MCTSを1本の木で行い、根の候補ごとの訪問数と報酬和を返す。
    // opts: {sims, c, scale, meepleProb, depth, w(線形の重み), late}
    searchStats(S, opts) {
      this.nn = opts.nn || null;
      const P = this.P, rng = this.rng;
      const sims = Math.max(1, opts.sims), c = opts.c, scale = opts.scale, mp = opts.meepleProb;
      const depth = opts.depth, ew = opts.w, late = opts.late || 0;
      const k0 = this.genPlacements(S, S.sc[SC_CUR], false);
      const rpCell = this.outCell.slice(0, k0), rpG = this.outG.slice(0, k0);
      const agg1 = new Float64Array(k0), aggw1 = new Float64Array(k0);
      const agg2 = new Float64Array(k0 * (P + 1)), aggw2 = new Float64Array(k0 * (P + 1));
      const root = copyState(S);
      // 山札の未公開部分（引き済みの手元タイルを除く残り）をシャッフル
      const deck = root.deck, lo = root.sc[SC_DRAW];
      for (let i = NT - 2; i > lo; i--) {
        const j = rng.randint(lo, i + 1);
        const tmp = deck[i]; deck[i] = deck[j]; deck[j] = tmp;
      }
      const N = sims + 2, POOL = N * 160;
      const par = new Int32Array(N).fill(-1), fch = new Int32Array(N).fill(-1), nxt = new Int32Array(N).fill(-1);
      const ntype = new Int8Array(N), kcell = new Int32Array(N), kg = new Int16Array(N), kpiece = new Int16Array(N).fill(-1);
      const vis = new Int32Array(N), wsum = new Float64Array(N), mover = new Int8Array(N).fill(-1);
      const ostart = new Int32Array(N), ocnt = new Int32Array(N).fill(-1);
      const optA = new Int32Array(POOL), optB = new Int16Array(POOL);
      const path = new Int32Array(NT * 2 + 4);
      const fbuf = new Float64Array(NF), fbuf1 = new Float64Array(NF);
      const W = copyState(root), wsc = W.sc;
      const dot = f => { let v = 0; for (let q = 0; q < NF; q++) v += ew[q] * f[q]; return v; };
      const reward = diff => (scale <= 0 ? (diff > 0 ? 1 : diff === 0 ? 0.5 : 0) : 0.5 + 0.5 * Math.tanh(diff / scale));
      let poolUsed = 0, nNodes = 1;
      for (let it = 0; it < sims; it++) {
        copyInto(W, root);
        let node = 0, plen = 1;
        path[0] = 0;
        for (;;) {
          const t = ntype[node];
          if (ocnt[node] < 0) { // 選択肢の初期化
            ostart[node] = poolUsed;
            let cnt = 0;
            if (t === 0) {
              if (wsc[SC_OVER] === 0) {
                const k = this.genPlacements(W, wsc[SC_CUR], false);
                for (let j = 0; j < k; j++) {
                  if (poolUsed + cnt < POOL) { optA[poolUsed + cnt] = this.outCell[j]; optB[poolUsed + cnt] = this.outG[j]; cnt++; }
                }
              }
            } else {
              optA[poolUsed + cnt++] = -1;
              if (wsc[SC_SUP0 + wsc[SC_PL]] > 0) {
                for (let pi = 0; pi < this.npc[kg[node]]; pi++) {
                  if (this.pieceFree(W, kcell[node], kg[node], pi)) optA[poolUsed + cnt++] = pi;
                }
              }
            }
            poolUsed += cnt;
            ocnt[node] = cnt;
          }
          if (ocnt[node] > 0) { // 展開
            const cnt = ocnt[node], o = ostart[node];
            const idx = rng.randint(0, cnt);
            const a = optA[o + idx], b = optB[o + idx];
            optA[o + idx] = optA[o + cnt - 1];
            optB[o + idx] = optB[o + cnt - 1];
            ocnt[node] = cnt - 1;
            const nw = nNodes++;
            par[nw] = node;
            nxt[nw] = fch[node];
            fch[node] = nw;
            mover[nw] = wsc[SC_PL];
            if (t === 0) { ntype[nw] = 1; kcell[nw] = a; kg[nw] = b; }
            else { ntype[nw] = 0; kpiece[nw] = a; this.applyMove(W, kcell[node], kg[node], a); }
            path[plen++] = nw;
            node = nw;
            break;
          }
          if (fch[node] < 0) break; // 終端（選択肢なし）
          // 選択（UCT）
          let best = -1, bv = -1e30;
          const ln = Math.log(vis[node] + 1);
          for (let ch = fch[node]; ch >= 0; ch = nxt[ch]) {
            const v = wsum[ch] / vis[ch] + c * Math.sqrt(ln / vis[ch]);
            if (v > bv) { bv = v; best = ch; }
          }
          if (t === 1) this.applyMove(W, kcell[node], kg[node], kpiece[best]);
          node = best;
          path[plen++] = node;
        }
        // 評価
        if (ntype[node] === 1) this.applyMove(W, kcell[node], kg[node], -1);
        let v0, v1m;
        const useEval = ew && NT - 1 - wsc[SC_DRAW] > late;
        if (useEval && wsc[SC_OVER] === 0) {
          if (depth > 0) this.rollout(W, mp, depth, null, true);
          if (wsc[SC_OVER] === 0) {
            if (this.nn) [v0, v1m] = this.nnueBoth(W, ew, fbuf);
            else { this.featuresBoth(W, fbuf, fbuf1); v0 = dot(fbuf); v1m = dot(fbuf1); }
          }
          else { v0 = wsc[SC_S0] - wsc[SC_S0 + 1]; v1m = -v0; }
        } else {
          let s0, s1;
          if (wsc[SC_OVER] === 1) { s0 = wsc[SC_S0]; s1 = wsc[SC_S0 + 1]; }
          else [s0, s1] = this.rollout(W, mp, ew ? -1 : depth, null);
          v0 = s0 - s1; v1m = -v0;
        }
        for (let q = 0; q < plen; q++) {
          const nd = path[q];
          vis[nd]++;
          if (mover[nd] >= 0) wsum[nd] += reward(mover[nd] === 0 ? v0 : v1m);
        }
      }
      // 根の訪問数を集計
      for (let ch = fch[0]; ch >= 0; ch = nxt[ch]) {
        for (let k = 0; k < k0; k++) {
          if (rpCell[k] !== kcell[ch] || rpG[k] !== kg[ch]) continue;
          agg1[k] += vis[ch];
          aggw1[k] += wsum[ch];
          for (let gc = fch[ch]; gc >= 0; gc = nxt[gc]) {
            agg2[k * (P + 1) + kpiece[gc] + 1] += vis[gc];
            aggw2[k * (P + 1) + kpiece[gc] + 1] += wsum[gc];
          }
          break;
        }
      }
      return { cells: rpCell, gs: rpG, agg1, aggw1, agg2, aggw2 };
    }

    // 根局面 S から [マス, 向きID, 断片(-1はなし)] を返す
    search(S, opts) {
      this.nn = opts.nn || null; // NNUE 風の評価（R-027、nnue.py）。無ければ線形
      if (opts.rsel > 0 && opts.w) return this.searchReselect(S, opts);
      const P = this.P, st = this.searchStats(S, opts);
      let top = -1;
      for (const v of st.agg1) top = Math.max(top, v);
      const cands = [];
      st.agg1.forEach((v, k) => { if (v === top) cands.push(k); });
      const bk = cands[this.rng.randint(0, cands.length)];
      let bp = -1, best2 = 0;
      for (let q = 0; q <= P; q++) {
        if (st.agg2[bk * (P + 1) + q] > best2) { best2 = st.agg2[bk * (P + 1) + q]; bp = q - 1; }
      }
      return [st.cells[bk], st.gs[bk], bp];
    }

    // 候補手ごとに、着手後に相手が引くタイル種別で平均した評価値（手番側視点の得点差）
    // （fast_mcts.next_tile_value。reply=true なら相手の一番良い返し手まで読む next_tile_reply_value）
    nextTileValue(S, cands, w, reply, beam, beam2, samples) {
      if (reply >= 3) return this.nextTileReply3(S, cands, w, beam || 1, beam2 || 1, samples || 0);
      if (reply >= 2) return this.nextTileReply2(S, cands, w, beam || 3);
      const P = this.P, me = S.sc[SC_PL], lo = S.sc[SC_DRAW], fbuf = new Float64Array(NF);
      const X = copyState(S), Y = copyState(S), out = [];
      const evalLin = (st, who) => this.value(st, who, w, fbuf);
      for (const [cell, g, piece] of cands) {
        if (lo >= NT - 1) { // この手で終局
          copyInto(X, S);
          this.applyMove(X, cell, g, piece);
          const d = X.sc[SC_S0] - X.sc[SC_S0 + 1];
          out.push(me === 0 ? d : -d);
          continue;
        }
        const seen = new Set();
        let tot = 0, wsum = 0;
        for (let j = lo; j < NT - 1; j++) {
          const t = S.deck[j];
          if (seen.has(t)) continue;
          seen.add(t);
          let n = 0;
          for (let q = lo; q < NT - 1; q++) if (S.deck[q] === t) n++;
          copyInto(X, S);
          X.deck[lo] = t;
          X.deck[j] = S.deck[lo];
          this.applyMove(X, cell, g, piece);
          if (X.sc[SC_OVER] !== 0 || X.sc[SC_CUR] !== t || X.sc[SC_DRAW] !== lo + 1) continue;
          if (!reply) { tot -= n * evalLin(X, 1 - me); wsum += n; continue; }
          const opp = X.sc[SC_PL], k = this.genPlacements(X, t, false);
          const rc = this.outCell.slice(0, k), rg = this.outG.slice(0, k);
          let best = Infinity;
          for (let q = 0; q < k; q++) {
            const npc = X.sc[SC_SUP0 + opp] > 0 ? this.npc[rg[q]] : 0;
            for (let pi = -1; pi < npc; pi++) {
              if (pi >= 0 && !this.pieceFree(X, rc[q], rg[q], pi)) continue;
              copyInto(Y, X);
              this.applyMove(Y, rc[q], rg[q], pi);
              let v;
              if (Y.sc[SC_OVER] !== 0) { const d = Y.sc[SC_S0] - Y.sc[SC_S0 + 1]; v = me === 0 ? d : -d; }
              else v = evalLin(Y, me);
              if (v < best) best = v;
            }
          }
          if (best < Infinity) { tot += n * best; wsum += n; }
        }
        out.push(wsum > 0 ? tot / wsum : NaN);
      }
      return out;
    }

    // 局面 Y の手番の人の全部の手を評価関数で採点し、手番の人に一番良い値を me 視点で返す（fast_mcts._side_best）
    sideBest(Y, Z, me, evalLin) {
      const mover = Y.sc[SC_PL], k = this.genPlacements(Y, Y.sc[SC_CUR], false);
      const rc = this.outCell.slice(0, k), rg = this.outG.slice(0, k);
      let best = mover === me ? -Infinity : Infinity, found = false;
      for (let q = 0; q < k; q++) {
        const npc = Y.sc[SC_SUP0 + mover] > 0 ? this.npc[rg[q]] : 0;
        for (let pi = -1; pi < npc; pi++) {
          if (pi >= 0 && !this.pieceFree(Y, rc[q], rg[q], pi)) continue;
          copyInto(Z, Y);
          this.applyMove(Z, rc[q], rg[q], pi);
          let v;
          if (Z.sc[SC_OVER] !== 0) { const d = Z.sc[SC_S0] - Z.sc[SC_S0 + 1]; v = me === 0 ? d : -d; }
          else v = evalLin(Z, me);
          found = true;
          if (mover === me ? v > best : v < best) best = v;
        }
      }
      return found ? best : NaN;
    }

    // nextTileValue の3手版（fast_mcts.next_tile_reply2_value）: 相手の返し手の1手読み上位 beam 手について、
    // 自分が次に引くタイル種別ごとの自分の一番良い手まで読んで平均し、相手はその最小の返し手を選ぶ
    nextTileReply2(S, cands, w, beam) {
      const me = S.sc[SC_PL], lo = S.sc[SC_DRAW], fbuf = new Float64Array(NF);
      const X = copyState(S), Y = copyState(S), Z = copyState(S), out = [];
      const evalLin = (st, who) => this.value(st, who, w, fbuf);
      for (const [cell, g, piece] of cands) {
        if (lo >= NT - 1) { // この手で終局
          copyInto(X, S);
          this.applyMove(X, cell, g, piece);
          const d = X.sc[SC_S0] - X.sc[SC_S0 + 1];
          out.push(me === 0 ? d : -d);
          continue;
        }
        const seen = new Set();
        let tot = 0, wsum = 0;
        for (let j = lo; j < NT - 1; j++) {
          const t = S.deck[j];
          if (seen.has(t)) continue;
          seen.add(t);
          let n = 0;
          for (let q = lo; q < NT - 1; q++) if (S.deck[q] === t) n++;
          copyInto(X, S);
          X.deck[lo] = t;
          X.deck[j] = S.deck[lo];
          this.applyMove(X, cell, g, piece);
          if (X.sc[SC_OVER] !== 0 || X.sc[SC_CUR] !== t || X.sc[SC_DRAW] !== lo + 1) continue;
          const opp = X.sc[SC_PL], k = this.genPlacements(X, t, false);
          const rc = this.outCell.slice(0, k), rg = this.outG.slice(0, k);
          const moves = [];
          for (let q = 0; q < k; q++) {
            const npc = X.sc[SC_SUP0 + opp] > 0 ? this.npc[rg[q]] : 0;
            for (let pi = -1; pi < npc; pi++) {
              if (pi >= 0 && !this.pieceFree(X, rc[q], rg[q], pi)) continue;
              copyInto(Y, X);
              this.applyMove(Y, rc[q], rg[q], pi);
              if (Y.sc[SC_OVER] !== 0) { const d = Y.sc[SC_S0] - Y.sc[SC_S0 + 1]; moves.push({ v: me === 0 ? d : -d, end: true, cell: rc[q], g: rg[q], pi }); }
              else moves.push({ v: evalLin(Y, me), end: false, cell: rc[q], g: rg[q], pi });
            }
          }
          if (!moves.length) continue;
          // 相手に良い（me 視点で小さい）順。同じ値は列挙順（numpy の argsort と同じになるよう安定に）
          const order = moves.map((m, i) => i).sort((a, b) => moves[a].v - moves[b].v || a - b);
          let best = Infinity;
          for (let b = 0; b < Math.min(beam, moves.length); b++) {
            const m = moves[order[b]];
            let v3;
            if (m.end) v3 = m.v;
            else {
              const seen2 = new Set();
              let t2 = 0, w2 = 0;
              for (let j2 = lo + 1; j2 < NT - 1; j2++) {
                const u = X.deck[j2];
                if (seen2.has(u)) continue;
                seen2.add(u);
                let n2 = 0;
                for (let q = lo + 1; q < NT - 1; q++) if (X.deck[q] === u) n2++;
                copyInto(Y, X);
                Y.deck[lo + 1] = u;
                Y.deck[j2] = X.deck[lo + 1];
                this.applyMove(Y, m.cell, m.g, m.pi);
                if (Y.sc[SC_OVER] !== 0) { const d = Y.sc[SC_S0] - Y.sc[SC_S0 + 1]; t2 += n2 * (me === 0 ? d : -d); w2 += n2; continue; }
                if (Y.sc[SC_CUR] !== u || Y.sc[SC_DRAW] !== lo + 2) continue;
                const v = this.sideBest(Y, Z, me, evalLin);
                if (!Number.isNaN(v)) { t2 += n2 * v; w2 += n2; }
              }
              v3 = w2 > 0 ? t2 / w2 : m.v;
            }
            if (v3 < best) best = v3;
          }
          tot += n * best;
          wsum += n;
        }
        out.push(wsum > 0 ? tot / wsum : NaN);
      }
      return out;
    }

    // 局面 X の手番の人の全部の手を1手読み（me 視点の評価値、終局する手は実際の得点差）で採点する（fast_mcts._rank_moves）
    rankMoves(X, Y, me, evalLin) {
      const mover = X.sc[SC_PL], k = this.genPlacements(X, X.sc[SC_CUR], false);
      const rc = this.outCell.slice(0, k), rg = this.outG.slice(0, k), moves = [];
      for (let q = 0; q < k; q++) {
        const npc = X.sc[SC_SUP0 + mover] > 0 ? this.npc[rg[q]] : 0;
        for (let pi = -1; pi < npc; pi++) {
          if (pi >= 0 && !this.pieceFree(X, rc[q], rg[q], pi)) continue;
          copyInto(Y, X);
          this.applyMove(Y, rc[q], rg[q], pi);
          if (Y.sc[SC_OVER] !== 0) { const d = Y.sc[SC_S0] - Y.sc[SC_S0 + 1]; moves.push({ v: me === 0 ? d : -d, end: true, cell: rc[q], g: rg[q], pi }); }
          else moves.push({ v: evalLin(Y, me), end: false, cell: rc[q], g: rg[q], pi });
        }
      }
      return moves;
    }

    // nextTileValue の4手版（fast_mcts.next_tile_reply3_value）: 相手の返し手（上位 beam 手）→自分の次の手
    // （タイル種別ごとに上位 beam2 手）→相手の次の返し手まで読む。4手目で相手が引くタイルは samples 枚の抽選
    // （0 なら全種別）。抽選は局面と手から決まる疑似乱数（mix32）で、Python 版と同じ値になる
    nextTileReply3(S, cands, w, beam, beam2, samples) {
      const me = S.sc[SC_PL], lo = S.sc[SC_DRAW], fbuf = new Float64Array(NF);
      const X = copyState(S), Y = copyState(S), Z = copyState(S), W = copyState(S), out = [];
      const evalLin = (st, who) => this.value(st, who, w, fbuf);
      const diffMe = st => { const d = st.sc[SC_S0] - st.sc[SC_S0 + 1]; return me === 0 ? d : -d; };
      // 4手目: 自分の手 m を指したあと、相手が引くタイルごとの相手の一番良い手の値の平均
      const fourth = (Yb, m, h0) => {
        let t4 = 0, w4 = 0;
        const one = (x4, j4, n4) => {
          copyInto(Z, Yb);
          Z.deck[lo + 2] = x4;
          Z.deck[j4] = Yb.deck[lo + 2];
          this.applyMove(Z, m.cell, m.g, m.pi);
          if (Z.sc[SC_OVER] !== 0) { t4 += n4 * diffMe(Z); w4 += n4; return; }
          if (Z.sc[SC_CUR] !== x4 || Z.sc[SC_DRAW] !== lo + 3) return;
          const v = this.sideBest(Z, W, me, evalLin);
          if (!Number.isNaN(v)) { t4 += n4 * v; w4 += n4; }
        };
        if (samples <= 0) {
          const seen4 = new Set();
          for (let j4 = lo + 2; j4 < NT - 1; j4++) {
            const x4 = Yb.deck[j4];
            if (seen4.has(x4)) continue;
            seen4.add(x4);
            let n4 = 0;
            for (let q = lo + 2; q < NT - 1; q++) if (Yb.deck[q] === x4) n4++;
            one(x4, j4, n4);
          }
        } else {
          const nrest = NT - 1 - (lo + 2);
          let h = h0;
          for (let k4 = 0; k4 < samples; k4++) {
            h = mix32((h + k4 * 0x9E3779B9) >>> 0);
            const j4 = lo + 2 + (h % nrest);
            one(Yb.deck[j4], j4, 1);
          }
        }
        return w4 > 0 ? t4 / w4 : m.v;
      };
      cands.forEach(([cell, g, piece], ci) => {
        if (lo >= NT - 1) { // この手で終局
          copyInto(X, S);
          this.applyMove(X, cell, g, piece);
          out.push(diffMe(X));
          return;
        }
        const seen = new Set();
        let tot = 0, wsum = 0;
        for (let j = lo; j < NT - 1; j++) {
          const t = S.deck[j];
          if (seen.has(t)) continue;
          seen.add(t);
          let n = 0;
          for (let q = lo; q < NT - 1; q++) if (S.deck[q] === t) n++;
          copyInto(X, S);
          X.deck[lo] = t;
          X.deck[j] = S.deck[lo];
          this.applyMove(X, cell, g, piece);
          if (X.sc[SC_OVER] !== 0 || X.sc[SC_CUR] !== t || X.sc[SC_DRAW] !== lo + 1) continue;
          const moves = this.rankMoves(X, Y, me, evalLin);
          if (!moves.length) continue;
          const order = moves.map((m, i) => i).sort((a, b) => moves[a].v - moves[b].v || a - b);
          let best = Infinity;
          for (let b = 0; b < Math.min(beam, moves.length); b++) {
            const m = moves[order[b]];
            if (m.end) { if (m.v < best) best = m.v; continue; }
            const seen2 = new Set();
            let t2 = 0, w2 = 0;
            for (let j2 = lo + 1; j2 < NT - 1; j2++) {
              const u = X.deck[j2];
              if (seen2.has(u)) continue;
              seen2.add(u);
              let n2 = 0;
              for (let q = lo + 1; q < NT - 1; q++) if (X.deck[q] === u) n2++;
              copyInto(Y, X);
              Y.deck[lo + 1] = u;
              Y.deck[j2] = X.deck[lo + 1];
              this.applyMove(Y, m.cell, m.g, m.pi);
              if (Y.sc[SC_OVER] !== 0) { t2 += n2 * diffMe(Y); w2 += n2; continue; }
              if (Y.sc[SC_CUR] !== u || Y.sc[SC_DRAW] !== lo + 2) continue;
              const mine = this.rankMoves(Y, Z, me, evalLin);
              if (!mine.length) continue;
              const order2 = mine.map((x, i) => i).sort((a, c) => mine[c].v - mine[a].v || a - c);
              let mv = -Infinity;
              for (let b2 = 0; b2 < Math.min(beam2, mine.length); b2++) {
                const r2 = mine[order2[b2]];
                const h0 = (lo * 7919 + ci * 104729 + t * 1299709 + b * 15485863 + u * 32452843 + b2 * 49979687) >>> 0;
                const v4 = r2.end || lo + 2 >= NT - 1 ? r2.v : fourth(Y, r2, h0);
                if (v4 > mv) mv = v4;
              }
              t2 += n2 * mv;
              w2 += n2;
            }
            const v3 = w2 > 0 ? t2 / w2 : m.v;
            if (v3 < best) best = v3;
          }
          if (best < Infinity) { tot += n * best; wsum += n; }
        }
        out.push(wsum > 0 ? tot / wsum : NaN);
      });
      return out;
    }

    // 探索の訪問数の上位 rk 候補（配置×ミープル）を、探索の平均報酬を得点差に戻した値と
    // nextTileValue を (1-rsel):rsel で混ぜた値で選び直す（FastMCTSAgent.choose_reselect）
    searchReselect(S, opts) {
      const P = this.P, st = this.searchStats(S, opts);
      const all = [];
      for (let k = 0; k < st.cells.length; k++) {
        for (let q = 0; q <= P; q++) {
          const n = st.agg2[k * (P + 1) + q];
          if (n > 0) all.push({ k, q, n, w: st.aggw2[k * (P + 1) + q] });
        }
      }
      if (!all.length) { // 探索が少なくミープルの節点まで届いていない
        let bk = 0;
        st.agg1.forEach((v, k) => { if (v > st.agg1[bk]) bk = k; });
        return [st.cells[bk], st.gs[bk], -1];
      }
      const top = all.map((o, i) => [o, i]).sort((a, b) => b[0].n - a[0].n || a[1] - b[1]).slice(0, opts.rk || 6).map(a => a[0]);
      if (top.length === 1 || opts.scale <= 0) return [st.cells[top[0].k], st.gs[top[0].k], top[0].q - 1];
      const val = this.nextTileValue(S, top.map(o => [st.cells[o.k], st.gs[o.k], o.q - 1]), opts.w, +opts.rr || 0, opts.rb, opts.rb2, opts.rsm);
      let b = 0, bv = -Infinity;
      top.forEach((o, i) => {
        const r = Math.min(Math.max(o.w / o.n, 0.0005), 0.9995);
        const dm = opts.scale * Math.atanh(2 * r - 1);
        const dn = Number.isNaN(val[i]) ? dm : val[i];
        const v = (1 - opts.rsel) * dm + opts.rsel * dn;
        if (v > bv) { bv = v; b = i; }
      });
      return [st.cells[top[b].k], st.gs[top[b].k], top[b].q - 1];
    }

    // 候補手ごとの AI の評価（puzzles.analyze）。diff は手番側視点の予想最終点差。訪問数の多い順
    analyze(S, opts) {
      const P = this.P, st = this.searchStats(S, opts);
      const out = [];
      for (let k = 0; k < st.cells.length; k++) {
        for (let q = 0; q <= P; q++) {
          const n = st.agg2[k * (P + 1) + q];
          if (n < 1) continue;
          let r = st.aggw2[k * (P + 1) + q] / n;
          r = Math.min(Math.max(r, 1e-6), 1 - 1e-6);
          out.push({ cell: st.cells[k], g: st.gs[k], piece: q - 1, visits: n, diff: opts.scale * Math.atanh(2 * r - 1) });
        }
      }
      // Python の sort は安定なので、同じ訪問数なら列挙順のまま
      return out.map((o, i) => [o, i]).sort((a, b) => b[0].visits - a[0].visits || a[1] - b[1]).map(a => a[0]);
    }

    // 1手先の予測得点差が最大の手（agents.GreedyAgent、ミープルのコスト0.5）
    greedy(S) {
      const me = S.sc[SC_PL], moves = this.legalMoves(S), W = copyState(S);
      let best = [], bestValue = -Infinity;
      for (const m of moves) {
        copyInto(W, S);
        this.applyMove(W, m[0], m[1], m[2]);
        const s = this.projected(W);
        const value = s[me] - s[1 - me] - (m[2] >= 0 ? 0.5 : 0);
        if (value > bestValue + 1e-9) { best = [m]; bestValue = value; }
        else if (Math.abs(value - bestValue) <= 1e-9) best.push(m);
      }
      return best[this.rng.randint(0, best.length)];
    }

    // ---- 終盤の厳密解（src/carcassonne/endgame.py の OBJ_WIN と best_move） --------------
    // 山札の残りが少ない局面を終局まで読み切り、勝つ確率（勝ち1・引き分け0.5・負け0）が最大の手を選ぶ。
    // 運の節点は残りの種類ごとに枚数で重み付け平均し、αβ（運の節点は Star1）で枝刈りする。値は先手視点。

    bagLeft(S) { return NT - 1 - S.sc[SC_DRAW]; }

    egState(d) {
      if (!this.egPool) this.egPool = [];
      while (this.egPool.length <= d) this.egPool.push(makeState(this.P));
      return this.egPool[d];
    }

    // applyMove から引き（draw）を除いたもの
    applyNoDraw(S, cell, g, piece) {
      const sc = S.sc, player = sc[SC_PL];
      this.placeTile(S, cell, g);
      if (piece >= 0) {
        const r = find(S.parent, (S.grid[cell] - 1) * this.P + piece);
        S.meep[r * 2 + player]++;
        sc[SC_SUP0 + player]--;
      }
      this.scoreAfterPlacement(S, cell, g);
      sc[SC_PL] = 1 - player;
    }

    egTerminal(S) {
      const d = S.sc[SC_S0] - S.sc[SC_S0 + 1];
      return d > 0 ? 1 : d === 0 ? 0.5 : 0;
    }

    // 手番の着手 [マス, 向きID, 断片] の一覧。order なら置いた直後の点差の良い順（安定な並べ替え）
    egMoves(S, order, d) {
      const sc = S.sc, me = sc[SC_PL];
      const k = this.genPlacements(S, sc[SC_CUR], false);
      const cells = this.outCell.slice(0, k), gs = this.outG.slice(0, k), out = [];
      const X = this.egState(d);
      for (let q = 0; q < k; q++) {
        const npc = sc[SC_SUP0 + me] > 0 ? this.npc[gs[q]] : 0;
        for (let pi = -1; pi < npc; pi++) {
          if (pi >= 0 && !this.pieceFree(S, cells[q], gs[q], pi)) continue;
          let key = 0;
          if (order) {
            copyInto(X, S);
            this.applyNoDraw(X, cells[q], gs[q], pi);
            const df = X.sc[SC_S0] - X.sc[SC_S0 + 1];
            key = me === 0 ? -df : df;
          }
          out.push([cells[q], gs[q], pi, key]);
        }
      }
      if (order) out.sort((a, b) => a[3] - b[3]);
      return out;
    }

    // 着手の直後（まだ引いていない）局面の値
    egChance(S, alpha, beta, d) {
      const lo = S.sc[SC_DRAW], end = NT - 1;
      const X = this.egState(d);
      if (lo >= end) { // S は呼び出し側の作業用の局面（次の手で写し直す）なので、そのまま終局させてよい
        S.sc[SC_CUR] = -1;
        this.finish(S);
        return this.egTerminal(S);
      }
      if (this.egDeadline && (++this.egTick & 1023) === 0 && nowMs() > this.egDeadline) throw EG_TIMEOUT;
      const n = end - lo, seen = new Uint8Array(128);
      let done = 0, rem = 1;
      for (let j = lo; j < end; j++) {
        const t = S.deck[j];
        if (seen[t]) continue;
        seen[t] = 1;
        let c = 0;
        for (let q = lo; q < end; q++) if (S.deck[q] === t) c++;
        const p = c / n;
        rem -= p;
        const a = Math.max(0, (alpha - done - rem) / p), b = Math.min(1, (beta - done) / p);
        copyInto(X, S);
        X.deck[j] = X.deck[lo];
        X.deck[lo] = t;
        X.sc[SC_DRAW] = lo + 1;
        let v;
        if (this.genPlacements(X, t, true) > 0) {
          X.sc[SC_CUR] = t;
          v = this.egDecide(X, a, b, d + 1);
        } else {
          X.sc[SC_DISC]++; // 置けないタイルは捨てて引き直す
          v = this.egChance(X, a, b, d + 1);
        }
        done += p * v;
        if (done + rem <= alpha) return done + rem;
        if (done >= beta) return done;
      }
      return done;
    }

    // 手番の局面の値（先手は最大、後手は最小を選ぶ）
    egDecide(S, alpha, beta, d) {
      const me = S.sc[SC_PL];
      const moves = this.egMoves(S, S.sc[SC_DRAW] < NT - 1, d);
      const X = this.egState(d);
      let best = me === 0 ? -1 : 2;
      for (const [cell, g, piece] of moves) {
        copyInto(X, S);
        this.applyNoDraw(X, cell, g, piece);
        if (me === 0) {
          const v = this.egChance(X, Math.max(alpha, best), beta, d + 1);
          if (v > best) best = v;
          if (best >= beta) return best;
        } else {
          const v = this.egChance(X, alpha, Math.min(beta, best), d + 1);
          if (v < best) best = v;
          if (best <= alpha) return best;
        }
      }
      return best;
    }

    // 勝率最大の手 [マス, 向きID, 断片] と値（先手視点）。prefer（探索の手）より厳密に良い手が無ければ prefer
    endgameBest(S, prefer, budgetMs) {
      const eps = 1e-9, me = S.sc[SC_PL];
      let moves = this.egMoves(S, true, 0).map(m => [m[0], m[1], m[2]]);
      if (prefer) moves = [prefer].concat(moves.filter(m => !(m[0] === prefer[0] && m[1] === prefer[1] && m[2] === prefer[2])));
      const X = this.egState(0);
      let best = null, bm = null;
      // budgetMs があれば、その時間で読み切れなかったときは、そこまでに確かめた手の中の最善を返す
      // （最初に prefer＝探索の手を読むので、探索の手より悪くはならない）。時間切れなら timedOut=true
      this.egDeadline = budgetMs > 0 ? nowMs() + budgetMs : 0;
      this.egTick = 0;
      this.egTimedOut = false;
      try {
        for (const m of moves) {
          let a = 0, b = 1;
          if (best !== null) { if (me === 0) a = best + eps; else b = best - eps; }
          if (a > b) break; // もう必勝・必敗に届いている
          copyInto(X, S);
          this.applyNoDraw(X, m[0], m[1], m[2]);
          const v = this.egChance(X, a, b, 1);
          if (best === null || (me === 0 && v > best + eps) || (me === 1 && v < best - eps)) { best = v; bm = m; }
        }
      } catch (err) {
        if (err !== EG_TIMEOUT) throw err;
        this.egTimedOut = true;
        if (bm === null) bm = prefer || moves[0];
      } finally {
        this.egDeadline = 0;
      }
      return [bm, best];
    }

    // ---- 表示・検証用 --------------------------------------------------------

    // 合法手の一覧 [マス, 向きID, 断片(-1はなし)]
    legalMoves(S) {
      const sc = S.sc, out = [];
      if (sc[SC_OVER]) return out;
      const k = this.genPlacements(S, sc[SC_CUR], false);
      const cells = this.outCell.slice(0, k), gs = this.outG.slice(0, k);
      const canMeeple = sc[SC_SUP0 + sc[SC_PL]] > 0;
      for (let j = 0; j < k; j++) {
        out.push([cells[j], gs[j], -1]);
        if (!canMeeple) continue;
        for (let pi = 0; pi < this.npc[gs[j]]; pi++) if (this.pieceFree(S, cells[j], gs[j], pi)) out.push([cells[j], gs[j], pi]);
      }
      return out;
    }

    // 盤上の断片 (x, y, 断片) にいまミープルがいるか（回収済みかの判定用）
    meepleAt(S, x, y, piece, player) {
      const t = S.grid[cellOf(x, y)] - 1;
      const r = find(S.parent, t * this.P + piece);
      return S.meep[r * 2 + player] > 0;
    }
  }

  const cellOf = (x, y) => (x + C0) * G + (y + C0);
  const xyOf = cell => [Math.floor(cell / G) - C0, (cell % G) - C0];

  const api = { G, C0, NT, NF, SC_N, SC_PL, SC_S0, SC_SUP0, SC_OVER, SC_DRAW, SC_CUR, SC_DISC, Engine, Rng, makeState, copyState, copyInto, cellOf, xyOf, find };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Carcassonne = api;
})(typeof self !== "undefined" ? self : this);
