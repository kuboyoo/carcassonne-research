// ブラウザだけで対局を進める（公開ページ docs/play.html 用）。
//
// web/play.html はローカルサーバー（scripts/play_human.py）に問い合わせて対局を進めるが、公開ページでは
// この window.LOCAL_API が同じ問い合わせに答える。対局の進め方と画面に渡すデータは
// src/carcassonne/webplay.py の HumanGame と同じ。AIの思考は Web Worker（play_worker.js）で行い、
// Worker が使えない環境（file:// で開いた場合など）では画面側で計算する（その間は画面が止まる）。
(function (root) {
  "use strict";
  const KIND_JA = { C: "πόλη", R: "δρόμος", F: "λιβάδι", M: "μοναστήρι" };

  // AIの1手 [マス, 向きID, 断片]。level は PLAY_DATA.levels のキー、seed で乱数を決める
  function aiMove(eng, data, S, level, seed) {
    eng.rng.seed(seed);
    const moves = eng.legalMoves(S);
    if (moves.length === 1) return moves[0];
    const lv = data.levels[level];
    if (lv.net) throw new Error("deep level needs its own worker");  // シャラクソンヌ・シャラクソンヌLite は deep/deep_worker.js が計算する
    if (!lv.sims) return eng.greedy(S);
    const move = eng.search(S, searchOpts(data, lv));
    // 山札の残りが少なければ、終局まで読み切った勝率最大の手で指す（FastMCTSAgent の endgame）
    // egMs があれば読み切りにかける時間の上限（遅い端末で長く待たせない。読み切れなければ探索の手か、そこまでで確かめた良い手）
    if (lv.eg && eng.bagLeft(S) <= lv.eg) return eng.endgameBest(S, move, lv.egMs || 0)[0];
    return move;
  }
  function searchOpts(data, lv) {
    return { sims: lv.sims, depth: lv.depth, c: 0.5, scale: 30, meepleProb: 0.3, w: Float64Array.from(data.eval.w), nn: lv.nn ? nnOf(data) : null, rsel: lv.rsel || 0, rk: lv.rk || 6, rr: +lv.rr || 0, rb: lv.rb || 3, rb2: lv.rb2 || 1, rsm: lv.rsm || 0 };
  }
  // 「標準」の NNUE 風の評価（build_play_page.nn_data）を、エンジンが使う形（埋め込みは全行の Float64Array）に一度だけ戻す
  let nnCache = null;
  function nnOf(data) {
    if (nnCache) return nnCache;
    const d = data.eval.nn;
    if (!d) return null;
    const bin = typeof atob === "function" ? atob(d.e8) : Buffer.from(d.e8, "base64").toString("binary");
    const E = new Float64Array(d.nt * d.H);
    d.rows.forEach((row, k) => {
      for (let i = 0; i < d.H; i++) {
        let b = bin.charCodeAt(k * d.H + i);
        if (b > 127) b -= 256;
        E[row * d.H + i] = b / d.scale;
      }
    });
    nnCache = { H: d.H, H2: d.H2, E, b0: Float64Array.from(d.b0), W1: Float64Array.from(d.W1), b1: Float64Array.from(d.b1), w2: Float64Array.from(d.w2), b2: d.b2 };
    return nnCache;
  }
  // Άνθρωπος間の手の採点用に、最強設定で候補手を解析する（webplay.make_coach）。公開ページでシャラクソンヌを動かせる端末では、
  // 代わりに deep/deep_worker.js の analyze が同じ形で答える（下の compute）
  function analyzeMoves(eng, data, S, seed) {
    eng.rng.seed(seed);
    return eng.analyze(S, searchOpts(data, data.levels.strong));
  }
  // 勝敗の内訳（再生の「勝敗の内訳を調べる」）の1手の採点: 手番のΆνθρωποςの全部の置き方を、2手先まで読んだ見積もり
  // （置いたあと相手が引く各タイルで相手の一番良い返し手まで読み、残りの枚数で平均した、手番側視点の予想得点差。
  // Engine.nextTileValue の reply=1。評価は「強い」と同じ線形評価）で比べ、v＝一番良い手の値、a＝指した手 played の値を返す。
  // 乱数も時間も使わないので、同じ局面ならどの端末・何回でも同じ値（2026-12-09: 対局中のおすすめと同じ探索で採点していたら、
  // 勝率を点に直す式と探索のぶれで、同じ対局の「AIのミス」が小江戸くん +36・シャラクソンヌ +122 と大きく違った）。
  // 終局する手は実際の点差になる。値が出ない（置いたあと相手が置けるタイルが無い）手は null
  function moveValues(eng, data, S, played) {
    eng.nn = null;  // 線形評価で読む（前の探索が「標準」の網を残していても）
    const moves = eng.legalMoves(S), key = m => m[0] + "," + m[1] + "," + m[2];
    if (!moves.some(m => key(m) === key(played))) moves.push(played);
    const val = eng.nextTileValue(S, moves, Float64Array.from(data.eval.w), 1);
    let v = null, a = null;
    moves.forEach((m, i) => {
      const x = val[i];
      if (Number.isNaN(x)) return;
      if (v === null || x > v) v = x;
      if (key(m) === key(played)) a = x;
    });
    return { v, a };
  }
  // Worker と画面側の両方で使う: 山札と着手列から局面を作り直して計算する
  function runJob(eng, data, job) {
    const S = eng.newGame(job.deck);
    for (const [cell, g, piece] of job.history) eng.applyMove(S, cell, g, piece);
    if (job.kind === "analyze") return analyzeMoves(eng, data, S, job.seed);
    if (job.kind === "value") return moveValues(eng, data, S, job.played);
    return aiMove(eng, data, S, job.level, job.seed);
  }

  // ---- 手の理由（なぜこの手か。docs/PLAY_DEEP.md「手の理由」） ------------------------------
  // 1文目は盤で起きた事実（完成させた地物と点・相手の地物への合流・ミープル）、2文目はAIが探索で比べた候補手との評価の差。
  // 評価の差はAIが実際に読んだ手（opts。analyze と同じ形 [{ cell, g, piece, visits, diff }]）どうしでだけ書き、
  // 読みの浅い手（訪問が少ない）とは比べない。played の手が opts に無ければ理由は出さない（null）
  const KIND_OF = ["C", "R", "F", "M"];  // エンジンの pkind（0 πόλη・1 δρόμος・2 λιβάδι・3 μοναστήρι）
  const WHY_MIN_VISITS = 4, WHY_MIN_SHARE = 0.05;
  // 置く前の局面 S で、cell に g の向きで置いたときに断片 pi がつながる既存の地物の根（Engine.pieceFree と同じたどり方）
  function oldRoots(eng, C, S, cell, g, pi) {
    const P = eng.P, out = new Set(), D = [1, C.G, -1, -C.G], k = eng.pkind[g * P + pi];
    if (k === 3) return out;
    if (k <= 1) {
      const sides = eng.psides[g * P + pi];
      for (let s = 0; s < 4; s++) {
        if (!((sides >> s) & 1)) continue;
        const nt = S.grid[cell + D[s]] - 1;
        if (nt >= 0) out.add(C.find(S.parent, nt * P + eng.sidepc[S.tg[nt] * 4 + (s + 2) % 4]));
      }
      return out;
    }
    const halves = eng.phalves[g * P + pi];
    for (let hh = 0; hh < 8; hh++) {
      if (!((halves >> hh) & 1)) continue;
      const s = hh >> 1, h = hh & 1, nt = S.grid[cell + D[s]] - 1;
      if (nt < 0) continue;
      const fp = eng.halfpc[S.tg[nt] * 8 + ((s + 2) % 4) * 2 + 1 - h];
      if (fp >= 0) out.add(C.find(S.parent, nt * P + fp));
    }
    return out;
  }
  // 手を指したときに盤で起きること: { gain, opp: 自分・相手に今入る点, closed: 自分が点を取る完成した地物の種類,
  //   share: 相手の地物に合流して { k, lead: 自分が多いか同数か }, grow: 自分の地物を広げた種類, meeple: ミープルを置いた種類 }
  function moveFacts(eng, C, S, cell, g, piece) {
    const P = eng.P, me = S.sc[C.SC_PL], W = C.copyState(S);
    eng.placeTile(W, cell, g);
    const base = (W.grid[cell] - 1) * P;
    if (piece >= 0) W.meep[C.find(W.parent, base + piece) * 2 + me]++;
    const f = { gain: 0, opp: 0, closed: [], share: null, grow: null, meeple: piece >= 0 ? KIND_OF[eng.pkind[g * P + piece]] : null };
    const seen = new Set();
    for (let i = 0; i < eng.npc[g]; i++) {
      const r = C.find(W.parent, base + i), k = eng.pkind[g * P + i];
      if (seen.has(r) || k === 3) continue;
      seen.add(r);
      const mm = W.meep[r * 2 + me], mo = W.meep[r * 2 + 1 - me];
      if (k <= 1 && W.opn[r] === 0) { if (mm > 0 && mm >= mo && !f.closed.includes(KIND_OF[k])) f.closed.push(KIND_OF[k]); continue; }
      const old = Array.from(oldRoots(eng, C, S, cell, g, i));
      const had = (r0, p) => S.meep[r0 * 2 + p] > 0;
      // 自分だけの地物と相手だけの地物を、この手でつないだ（置く前から両方いた地物を伸ばしただけのときは書かない）
      if (!f.share && mm > 0 && mo > 0 && mm >= mo && old.some(r0 => had(r0, 1 - me) && !had(r0, me)) && !old.some(r0 => had(r0, me) && had(r0, 1 - me))) {
        f.share = { k: KIND_OF[k], lead: mm > mo };
      } else if (!f.grow && mo === 0 && old.some(r0 => had(r0, me))) f.grow = KIND_OF[k];
    }
    // μοναστήρι（この手で周りが埋まった、自分のミープルのいるμοναστήρι）
    for (let dx = -1; dx <= 1; dx++) {
      for (let dy = -1; dy <= 1; dy++) {
        const c = cell + dx * C.G + dy, nt = W.grid[c] - 1;
        if (nt < 0) continue;
        const mp = eng.mpiece[W.tg[nt]];
        if (mp < 0) continue;
        const r = C.find(W.parent, nt * P + mp);
        if (W.meep[r * 2 + me] > 0 && eng.surrounded(W, c) && !f.closed.includes("M")) f.closed.push("M");
      }
    }
    eng.scoreAfterPlacement(W, cell, g);
    f.gain = W.sc[C.SC_S0 + me] - S.sc[C.SC_S0 + me];
    f.opp = W.sc[C.SC_S0 + 1 - me] - S.sc[C.SC_S0 + 1 - me];
    if (!f.gain) f.closed = [];
    return f;
  }
  function factText(f) {
    const K = c => KIND_JA[c];
    let t;
    if (f.gain > 0 && f.closed.length > 1) t = `Ολοκληρώθηκε: ${K(f.closed[0])} και ${K(f.closed[1])} (+${f.gain} πόντοι). `;
    else if (f.gain > 0 && f.closed.length) t = `Ολοκληρώθηκε: ${K(f.closed[0])} (+${f.gain} πόντοι). `;
    else if (f.share && f.share.lead) t = `Παίρνει στοιχείο του αντιπάλου: ${K(f.share.k)}. `;
    else if (f.share) t = `Ισοπαλία σε στοιχείο του αντιπάλου (${K(f.share.k)}): παίρνουν πόντους και οι δύο. `;
    else if (f.meeple) t = `Ακόλουθος τοποθετήθηκε: ${K(f.meeple)}. `;
    else if (f.grow) t = `Επεκτείνει δικό του στοιχείο: ${K(f.grow)}. `;
    else t = "Τοποθετεί μόνο το πλακίδιο και κρατά τους ακολούθους. ";
    if (f.opp > 0) t += `(αντίπαλος +${f.opp}) `;
    return t;
  }
  // 理由の文（無ければ null）。S は手の前の局面、played は [マス, 向きID, 断片]
  function moveWhy(eng, C, S, opts, played) {
    if (!Array.isArray(opts) || !opts.length) return null;
    const [cell, g, piece] = played, same = o => o.cell === cell && o.g === g && o.piece === piece;
    const mine = opts.find(same);
    if (!mine) return null;
    const facts = moveFacts(eng, C, S, cell, g, piece);
    let t = factText(facts);
    if (mine.exact) return t + `Υπολογισμένο ως το τέλος: ${Math.round(mine.win * 100)}% πιθανότητα νίκης.`;
    const floor = Math.max(WHY_MIN_VISITS, WHY_MIN_SHARE * mine.visits);
    const alts = opts.filter(o => !same(o) && !o.exact && o.visits >= floor);
    if (!alts.length) return t;
    const pts = d => Math.round(d);
    // 今すぐの点がこの手より多い手（先を見て、それを選ばなかった）
    let greedy = null, gg = facts.gain;
    for (const o of alts) {
      const e = moveFacts(eng, C, S, o.cell, o.g, o.piece).gain;
      if (e > gg) { gg = e; greedy = o; }
    }
    if (greedy && pts(mine.diff - greedy.diff) >= 1) return t + `Μακροπρόθεσμα περίπου ${pts(mine.diff - greedy.diff)} πόντους καλύτερη από κίνηση που δίνει αμέσως ${gg}.`;
    // 同じ置き方でミープルの置く・置かないを変えた手
    const flip = alts.filter(o => o.cell === cell && o.g === g && (o.piece < 0) !== (piece < 0)).sort((a, b) => b.diff - a.diff)[0];
    if (flip && pts(mine.diff - flip.diff) >= 1) {
      const d = pts(mine.diff - flip.diff);
      return t + (piece < 0 ? `Το να κρατήσει τον ακόλουθο είναι περίπου ${d} πόντους καλύτερο από το να τον βάλει εδώ.` : `Περίπου ${d} πόντους καλύτερη από το να μη βάλει ακόλουθο.`);
    }
    const next = alts.slice().sort((a, b) => b.diff - a.diff)[0], d = pts(mine.diff - next.diff);
    return t + (d >= 1 ? `Περίπου ${d} πόντους καλύτερη από τη δεύτερη καλύτερη κίνηση.` : "Αξιολογείται σχεδόν ίδια με άλλες κινήσεις – δύσκολη επιλογή.");
  }

  // 終局した対局の棋譜（研究用に送ってもらう形。src/carcassonne/human_games.py が検査して読む）。
  // C は Carcassonne（エンジンの定数）、g は LocalGame（deck・history・S・human_seat など）。名前は入れない
  function gameRecord(C, eng, data, g) {
    const sc = g.S.sc;
    return {
      v: 1,
      deck: Array.from(g.deck),
      moves: g.history.map(([cell, gi, piece]) => { const [x, y] = C.xyOf(cell); return [x, y, eng.gVi[gi], piece]; }),
      human_seat: g.human_seat,
      level: g.level,
      ai: data.levels[g.level].net ? deepConfig(data.levels[g.level].net).model.name : data.eval.champion ? data.eval.champion.name : null,
      coach: !!g.coach,
      hints: g.hints || 0,
      undos: g.undos || 0,
      scores: [sc[C.SC_S0], sc[C.SC_S0 + 1]],
      // 投了した対局（Άνθρωποςが自分の手番で投了。AIの勝ち）: 投了したΆνθρωποςの席。棋譜は投了までの手、得点はその時点の点。
      // 終局まで指した対局には付けない（human_games.normalize は投了の局を学習の終局得点差には使わない）
      ...(g.resigned !== null && g.resigned !== undefined ? { resigned: g.resigned } : {}),
    };
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { aiMove, analyzeMoves, moveValues, runJob, gameRecord, nnOf, moveWhy, isMobile, analyzeNets };
    return;
  }
  root.CarcassonneLocal = { aiMove, analyzeMoves, runJob, gameRecord };
  if (typeof document === "undefined") return; // Worker の中では画面用の部分は不要

  const C = root.Carcassonne, DATA = root.PLAY_DATA;
  const eng = new C.Engine(DATA.tables);
  const LIB = DATA.tiles;

  // ---- 思考（Worker） ----------------------------------------------------
  // Worker を2つまで用意し、コーチの解析とAIの手を同時に計算できるようにする（1つずつだと待ち時間が足し算になる）
  const cores = (typeof navigator !== "undefined" && navigator.hardwareConcurrency) || 4;
  const NWORKERS = Math.max(1, Math.min(2, cores - 1));
  const workers = [], queue = [];
  let jobId = 0, useWorkers = typeof Worker !== "undefined";
  // Worker にも、画面が読んだのと同じ版（?v=中身のハッシュ）のスクリプトを読ませる。URL が違うとブラウザは別のファイルとみなし、
  // 同じ3つのファイル（gzip で約70KB）を Worker ごとにもう一度読み込んでいた（2026-12-09 scripts/perf_bench.mjs で発見。docs/PERF.md）
  function workerUrl() {
    const doc = root.document;
    const src = name => {
      const el = doc && doc.querySelector && doc.querySelector(`script[src^="${name}"]`);
      return el ? el.getAttribute("src") : name;
    };
    const q = new URLSearchParams({ d: src("play_data.js"), e: src("carcassonne_engine.js"), l: src("play_local.js") });
    return "play_worker.js?" + q.toString();
  }
  function startWorker() {
    let w;
    try { w = new Worker(workerUrl()); } catch (err) { return null; }
    const slot = { w, job: null };
    w.onmessage = e => {
      const j = slot.job;
      slot.job = null;
      if (j && j.id === e.data.id) {
        if (e.data.error) j.reject(new Error(e.data.error));
        else j.resolve(e.data.result);
      }
      pump();
    };
    // 読み込めなかったときは画面側の計算に切り替え、待っている計算もやり直す
    w.onerror = e => {
      if (typeof window !== "undefined" && window.bugNote) window.bugNote("worker", "play_worker: " + ((e && e.message) || "error"));  // 画面側で続けるが、不具合として知らせられるように
      useWorkers = false;
      const pend = workers.filter(s => s.job).map(s => s.job).concat(queue.splice(0));
      workers.length = 0;
      for (const j of pend) computeHere(j.job).then(j.resolve, j.reject);
    };
    return slot;
  }
  function pump() {
    while (queue.length && useWorkers) {
      let slot = workers.find(s => !s.job);
      if (!slot && workers.length < NWORKERS) {
        slot = startWorker();
        if (!slot) { useWorkers = false; break; }
        workers.push(slot);
      }
      if (!slot) return;
      const j = queue.shift();
      slot.job = j;
      slot.w.postMessage({ ...j.job, id: j.id });
    }
    if (!useWorkers) for (const j of queue.splice(0)) computeHere(j.job).then(j.resolve, j.reject);
  }
  // 画面を描き直す時間を与えてから計算する
  function computeHere(job) {
    return new Promise(resolve => setTimeout(() => resolve(runJob(eng, DATA, job)), 30));
  }
  // job.history はその時点の写しを渡す（計算が始まる前に対局が進んでも混ざらないように）
  function compute(job) {
    job = { ...job, history: job.history.slice() };
    // シャラクソンヌ・シャラクソンヌLite の手は、探索で比べた候補手（opts。手の理由に使う）も手の配列に付けて返す
    const net = job.kind === "move" && DATA.levels[job.level].net;
    if (net) return deepCompute(net, job).then(r => Object.assign(r.move.slice(), { opts: r.opts || null }));
    // おすすめの手（ヒント・初心者モードの採点・再生の採点）は、ふだんは JS エンジンの最強設定（小江戸くん）が出す。
    // 網のAI（シャラクソンヌ・シャラクソンヌLite）が出すのは、その網をこの端末で既に使っているときだけ（下の analyzeNets・deepAnalyze）。
    // 2026-12-09 satou「前の版より重くなった」: 12/1 から既定の「やさしい」＋初心者モードでも毎手シャラクソンヌ（網29MB・メモリ約+0.9GB）で採点し、
    // AIの手がその解析を待っていた（scripts/perf_bench.mjs で 11/29 の版と比べて分かった。docs/PERF.md）
    if (job.kind === "analyze") return deepAnalyze(job);
    return computeJs(job);
  }
  function computeJs(job) {
    if (!useWorkers) return computeHere(job);
    return new Promise((resolve, reject) => {
      queue.push({ id: ++jobId, job, resolve, reject });
      pump();
    });
  }
  // おすすめの手を出してよい網（強い順）: 対局中の強さの網（job.net）と、ページを開いてから読み込んだ網（used。「勝率を表示」を押した・その強さと対局した）。
  // 使っていない網を、おすすめの手のために読み込むことはしない。「深く読む」（job.reread）は Lite のおすすめにだけ出るので Lite だけ
  function analyzeNets(job, nets) {
    return job.reread ? ["lite"] : ["deep", "lite"].filter(net => job.net === net || nets[net].used);
  }
  // おすすめの手: 上の網のうち動かせる最初のAIで出し、無ければ・計算に失敗したら JS エンジンの最強設定で出す。「深く読む」は代わりのAIでは出さない
  async function deepAnalyze(job) {
    for (const net of analyzeNets(job, NETS)) {
      if (!(await deepSupport())[net]) continue;
      try { return byAi(await deepCompute(net, job), net); }
      catch (err) { if (job.reread) throw err; }  // やめたときもここに来る
    }
    // 「深く読む」は Lite でしか出せない。Lite を使えなくなっていたら、小江戸くんの浅い結果を「読み直し済み」として返さず失敗にする（元のおすすめのまま）
    if (job.reread) throw new Error("reread needs Lite");  // 画面には出ない（deepRead が受けて元のおすすめのまま）
    return byAi(await computeJs(job), "js");
  }
  // おすすめの手を出したAI（"deep" シャラクソンヌ／"lite" シャラクソンヌLite／"js" 小江戸くん＝JS エンジンの「強い」）を候補手ごとに書く。画面にどのAIの手かを出すため
  // （2026-12 X で「おすすめが悪手では」と聞かれたとき、どちらのAIの手か画面から分からなかった）
  function byAi(opts, by) {
    if (Array.isArray(opts)) for (const o of opts) o.by = by;
    return opts;
  }

  // ---- シャラクソンヌ・シャラクソンヌLite（docs/PLAY_DEEP.md） -----------------------
  // 専用の Worker（deep/deep_worker.js。WASM の探索と網）で計算する。Worker は網ごとに1つで、最初の計算で作る。
  // "deep" ＝ シャラクソンヌ（E12、WebGPU。PC だけ）、"lite" ＝ シャラクソンヌLite（小さい網、WASM。どの端末でも）。
  // plan は試す方式の順（lite1 は1スレッド）。失敗か音沙汰なしで次の方式へ進み、戻らない。最後の方式も失敗したら dead:
  // 開いている間はその網を使わない（失敗のたびに網を読み直し、エラーを出し続けないように。指し手は小江戸くん、おすすめの手は次のAIへ）
  const NETS = {
    deep: { plan: ["gpu", "gpu"], step: 0, worker: null, used: false, jobs: new Map(), rate: null, dead: false },
    lite: { plan: ["lite", "lite1"], step: 0, worker: null, used: false, jobs: new Map(), rate: null, dead: false, moves: 0 },
  };
  let deepOk = null, deepId = 0;
  // Worker から何も届かないまま DEEP_SILENT_MS たったら、止まったとみなして次の方式でやり直す
  // （iOS では GPU の処理が落ちても Worker にエラーが来ず、AIの手番のまま止まることがある）
  const DEEP_SILENT_MS = 60000;
  // スマホ・タブレットか（docs/PLAY_DEEP.md「端末の区分」）。iPadOS は Mac と名乗るので、タッチの点の数で見分ける
  function isMobile(nav) {
    return !!(nav.userAgentData && nav.userAgentData.mobile) || /Android|iPhone|iPad|iPod/.test(nav.userAgent || "") || (nav.platform === "MacIntel" && nav.maxTouchPoints > 1);
  }
  // WASM の SIMD があるか（ONNX Runtime Web に必須。v128 を返すだけの関数が通るかで見る）
  function hasSimd() {
    try { return WebAssembly.validate(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0, 1, 5, 1, 96, 0, 1, 123, 3, 2, 1, 0, 10, 10, 1, 8, 0, 65, 0, 253, 15, 253, 98, 11])); }
    catch (err) { return false; }
  }
  // この端末では動かさない理由（null なら動かしてよい）。"memory": メモリが足りずブラウザごと落ちる端末。
  // 2026-12-07 iPhone 16 で、シャラクソンヌの思考中に Safari がページを落として読み込み直した（利用者の動画で確認。
  // 網と WebGPU で数百MB 使う。docs/PLAY_DEEP.md「メモリ」）。計算の途中でページが落ちたら（cc_<網>_busy が残ったまま
  // 開き直されたら）、その端末ではその網をしばらく使わない（落ちては読み込み直すのを繰り返さないように）。網ごとに見張る
  function deepBlocked(net, alive = false) {
    try {
      const st = root.localStorage, busy = `cc_${net}_busy`, offKey = `cc_${net}_off`;
      if (st.getItem(busy) && !alive) { st.removeItem(busy); st.setItem(offKey, String(Date.now())); }
      const off = Number(st.getItem(offKey) || 0);
      if (off && Date.now() - off < 14 * 864e5) return "memory";  // 2週間たったら（ブラウザが新しくなっているかもしれないので）また試す
    } catch (err) { /* 保存できないブラウザでは見張らない */ }
    return null;
  }
  // 印が残っていても、ほかのタブでその網がいま計算中なら落ちたのではない（localStorage はタブで共有。2026-12-09 Codex の指摘）。
  // BroadcastChannel で「計算中のタブはあるか」を聞き、0.3秒で返事が無ければ落ちたとみなす。deepCan（deepSupport）の前に1度だけ決める
  const deepBlock = { deep: null, lite: null };
  const BUSY_CH = "cc_deep_busy";
  const busyListen = typeof BroadcastChannel !== "undefined" ? new BroadcastChannel(BUSY_CH) : null;
  if (busyListen) busyListen.onmessage = (e) => {
    const net = e.data && e.data.ping;
    if (NETS[net] && NETS[net].jobs.size > 0) busyListen.postMessage({ pong: net });
  };
  function busyElsewhere(net) {
    return new Promise(resolve => {
      const ch = new BroadcastChannel(BUSY_CH);
      const done = (v) => { clearTimeout(timer); ch.close(); resolve(v); };
      const timer = setTimeout(() => done(false), 300);
      ch.onmessage = (e) => { if (e.data && e.data.pong === net) done(true); };
      ch.postMessage({ ping: net });
    });
  }
  let busyChecked = null;
  function checkBusy() {
    if (!busyChecked) busyChecked = (async () => {
      for (const net of ["deep", "lite"]) {
        let alive = false;
        try { if (busyListen && root.localStorage.getItem(`cc_${net}_busy`)) alive = await busyElsewhere(net); } catch (err) { /* 保存できないブラウザ */ }
        deepBlock[net] = deepBlocked(net, alive);
      }
    })();
    return busyChecked;
  }
  function markDeepBusy(net, on) {
    try { if (on) root.localStorage.setItem(`cc_${net}_busy`, String(Date.now())); else root.localStorage.removeItem(`cc_${net}_busy`); } catch (err) { /* 同上 */ }
  }
  // 閉じる・移るのは落ちたのではないので消す（落ちたときは pagehide が来ない）
  // 裏に回したときも消す（裏のタブは OS がメモリのために閉じることがあり、それは計算で落ちたのではない）
  if (root.addEventListener) root.addEventListener("pagehide", () => { for (const net in NETS) markDeepBusy(net, false); });
  if (root.document && root.document.addEventListener) root.document.addEventListener("visibilitychange", () => { for (const net in NETS) markDeepBusy(net, root.document.visibilityState === "visible" && NETS[net].jobs.size > 0); });
  // この端末にその網を動かす力があるか { deep, lite }。deep は PC で WebGPU があるとき、lite は Worker と WASM の SIMD があるとき
  function deepCan() {
    if (!deepOk) deepOk = (async () => {
      await checkBusy();
      const nav = root.navigator || {}, can = { deep: false, lite: false };
      if (typeof Worker === "undefined" || !hasSimd() || !DATA.levels.deep) return can;
      // どの端末でも「シャラクソンヌ → Lite → 小江戸くん」の順に、動くものを使う（2026-12-09 satou「iPhone でもできる限りシャラクソンヌ、
      // できなければ Lite、それもできなければ小江戸くん」）。スマホでも WebGPU があればシャラクソンヌを選べる。メモリが足りずに落ちた端末は、
      // その網を2週間使わない（deepBlock）ので、次に開いたときは1つ下の AI になる。iPhone の WebKit では Lite のメモリが増え続けることがある
      // （iPhone シミュレーターで30手 6.6GB。#425 の ios-sim。docs/PLAY_DEEP.md「メモリ」）が、そのときも落ちた後は小江戸くんになる
      can.lite = !!DATA.levels.lite;
      try { can.deep = !!nav.gpu && !!(await nav.gpu.requestAdapter()); } catch (err) { can.deep = false; }
      if (can.lite && !can.deep && deepConfig("lite").coi) isolate();
      else if (!deepConfig("lite").coi) unisolate();
      return can;
    })();
    return deepOk;
  }
  // いまその網を使えるか { deep, lite }: 動かす力があり、動かせなくなっておらず（dead）、落ちた端末として止めてもいない（deepBlock）
  async function deepSupport() {
    const can = await deepCan();
    return { deep: can.deep && !NETS.deep.dead && !deepBlock.deep, lite: can.lite && !NETS.lite.dead && !deepBlock.lite };
  }
  // Lite が主役の端末（スマホと、WebGPU の無い PC）で、ページを隔離して WASM の複数スレッドを使えるようにする（coi_sw.js）。初めてのときは
  // Service Worker を入れてから1度だけ読み直す（途中の対局はこのブラウザに残してあるので続きから）。入れられない環境（アプリ内ブラウザなど）では何もしない ＝ 1スレッド
  function isolate() {
    const sw = root.navigator.serviceWorker;
    if (root.crossOriginIsolated || !sw || !root.isSecureContext || !root.location || !root.sessionStorage) return;
    sw.register(DATA.levels.deep.deep.base + "../coi_sw.js").then(() => sw.ready).then(() => {
      if (root.sessionStorage.getItem("cc_coi")) return;  // 読み直しても隔離されない環境で、くり返さない
      root.sessionStorage.setItem("cc_coi", "1");
      root.location.reload();
    }).catch(() => {});
  }
  // 止めるためのスイッチ: DEEP_LITE["coi"] を False にして公開し直すと、前に入れた coi_sw.js をこの端末から外す
  // （Service Worker は一度入るとサイトを読み直しても残るので、外す処理が無いと止められない）。次に開いたときから普通のページに戻る
  function unisolate() {
    const sw = root.navigator.serviceWorker;
    if (!sw || !sw.getRegistrations) return;
    sw.getRegistrations().then(rs => rs.forEach(r => {
      const w = r.active || r.waiting || r.installing;
      if (w && /\/coi_sw\.js$/.test(new URL(w.scriptURL).pathname)) r.unregister();
    })).catch(() => {});
  }
  // Lite の Worker を作り直すまでのAIの手の数（0 なら作り直さない）。点検のページ（diag/selftest.html）は sessionStorage の cc_diag で替えられる
  function liteRecycle(net) {
    if (net !== "lite") return 0;
    try {
      const d = JSON.parse((root.sessionStorage && root.sessionStorage.getItem("cc_diag")) || "{}");
      if (Number.isFinite(d.recycle)) return d.recycle;
    } catch (e) { /* 壊れた値は無視 */ }
    return deepConfig("lite").recycle || 0;
  }
  // 網ごとの設定（Lite は共通の設定に Lite の分を重ねる。deep_worker.js と同じ）
  function deepConfig(net) { const d = DATA.levels.deep.deep; return net === "lite" ? { ...d, ...d.lite } : d; }
  // 読み込みと「深く読む」の進み具合を画面の案内に出す（web/play.html の onLocalStatus。null で元の案内に戻す）
  function deepStatus(p) {
    if (!root.onLocalStatus || p.stage === "search") return;
    const mb = n => (n / 1e6).toFixed(0);
    if (p.stage === "ready") root.onLocalStatus(null);
    else if (p.stage === "model") root.onLocalStatus(`Φόρτωση Sharakussonne… (${mb(p.loaded)} / ${mb(p.total)} MB)`);
    else if (p.stage === "reread") {
      const left = Math.ceil((p.total - p.evals) / p.rate);
      root.onLocalStatus(`Βαθύτερη ανάγνωση… (${p.evals} / περίπου ${p.total} αξιολογήσεις, απομένουν περίπου ${left} δ.)`);
    } else root.onLocalStatus("Προετοιμασία Sharakussonne…");
  }
  // 「深く読む」の見込みの秒数: 読み直す手の数 moves（上位3手。採点ではΆνθρωποςの手も足して4手）× 引く種類 約4.5 × rereadSims 回を、
  // 直前に測った Lite の網の速さで割る（測る前は null）
  function deepReadSeconds(moves) {
    return NETS.lite.rate ? Math.ceil(moves * 4.5 * deepConfig("lite").rereadSims / NETS.lite.rate) : null;
  }
  // net は "deep" か "lite"、job.kind は "move"（AIの手）・"analyze"（おすすめの手）・"read"（局面の読み。下の「AIの読み」。"deep" だけ）。結果は deep_worker.js の result
  function deepCompute(net, job) {
    const N = NETS[net];
    return new Promise((resolve, reject) => {
      if (N.dead) return reject(new Error("disabled on this device"));
      const mode = N.plan[N.step];
      // Lite: AIの手を recycle 回考えた Worker は、手が空いていれば捨てて作り直す（網・ORT はブラウザのキャッシュから読み直す）。
      // iPhone（WebKit）では Worker の中のメモリが1手ごとに増え続け、返らなかった（2026-12-09 #425 の ios-sim。docs/PLAY_DEEP.md「メモリ」）
      const recycle = liteRecycle(net);
      if (N.worker && recycle && job.kind === "move" && N.moves >= recycle && !N.jobs.size) N.worker.retire();
      if (!N.worker) { N.worker = startDeepWorker(net, DATA.levels.deep.deep.base); N.moves = 0; }
      if (job.kind === "move") N.moves++;
      N.used = true;
      const id = ++deepId;
      if (!N.jobs.size) { N.worker.heard = Date.now(); markDeepBusy(net, true); }
      N.jobs.set(id, { job, resolve, reject });
      N.worker.postMessage({ id, mode: net === "lite" ? "lite" : "gpu", threads: mode === "lite", kind: job.kind, deck: job.deck, history: job.history, seed: job.seed, after: !!job.after, played: job.played || null, reread: !!job.reread });
    });
  }
  function startDeepWorker(net, base) {
    const N = NETS[net], w = new Worker(base + "deep_worker.js");
    w.heard = Date.now();  // 最後に Worker から届いた時刻（待つ手が無い間に頼んだときも、頼んだ時刻にする）
    const watch = setInterval(() => { if (N.jobs.size && Date.now() - w.heard > DEEP_SILENT_MS) w.fail("timeout"); }, 5000);
    // 失敗したら（読み込めない・GPU のエラー・止まったなど）Worker を捨て、待っている計算を次の方式でやり直す。
    // 最後の方式も失敗したら、開いている間はこの網を使わない（dead。呼び出し側が次のAIで出す）。
    // "stop"（「深く読む」をやめた）は失敗に数えず、待っている計算だけを断る
    w.fail = detail => {
      if (N.worker !== w) return;
      clearInterval(watch);
      const stop = detail === "stop", last = N.step === N.plan.length - 1;
      if (!stop && typeof window !== "undefined" && window.bugNote) window.bugNote("deep", `deep_worker ${net} ${N.plan[N.step]}: ${detail}`);
      w.terminate();
      N.worker = null;
      deepStatus({ stage: "ready" });
      const pend = Array.from(N.jobs.values());
      N.jobs.clear();
      markDeepBusy(net, false);
      if (!stop && last) N.dead = true;
      if (!stop && !last) N.step++;
      for (const j of pend) {
        if (stop || last) j.reject(new Error("Η Sharakussonne δεν μπόρεσε να εκτελεστεί: " + detail));
        else deepCompute(net, j.job).then(j.resolve, j.reject);
      }
    };
    // 手が空いている Worker を、失敗に数えずに捨てる（作り直しのため）
    w.retire = () => {
      if (N.worker !== w || N.jobs.size) return;
      clearInterval(watch);
      w.terminate();
      N.worker = null;
    };
    w.onmessage = e => {
      w.heard = Date.now();
      const j = N.jobs.get(e.data.id);
      if (!j) return;
      if (e.data.error) return w.fail(e.data.error);
      if (e.data.progress) return deepStatus(e.data.progress);
      N.jobs.delete(e.data.id);
      if (!N.jobs.size) markDeepBusy(net, false);
      if (e.data.rate) N.rate = e.data.rate;
      j.resolve(e.data.result);
    };
    w.onerror = e => w.fail(e.message || "worker");
    return w;
  }
  // 「深く読む」をやめる: Lite の Worker ごと止める（次の計算で作り直す。網はブラウザのキャッシュから読む）
  function deepStop() {
    if (NETS.lite.worker) NETS.lite.worker.fail("stop");
  }

  // おすすめの手を出したAIの名前（候補手の by。古い保存の手には無いので空）
  function byText(b) {
    if (b.by === "deep") return " (πρόταση του Sharakussonne)";
    // Lite は終盤（山札の残り4〜6枚）の読み直しを「深く読む」を押したときだけ行う（docs/PLAY_DEEP.md「深く読む」）
    if (b.by === "lite") return " (πρόταση του Sharakussonne Lite)" + (b.late ? " (το τέλος δεν ξαναδιαβάστηκε: ενδεικτικά)" : b.reread ? " (το τέλος ξαναδιαβάστηκε)" : "");
    if (b.by === "js") return " (πρόταση του Κοέντο-κουν)";
    return "";
  }
  function coachText(c) {
    return coachBody(c) + byText(c.best);
  }
  function coachBody(c) {
    const b = c.best;
    const ai = `η ΤΝ θα έπαιζε στο μωβ διάστικτο τετράγωνο, ${b.kind ? "ακόλουθος: " + b.kind + "" : "χωρίς ακόλουθο"}`;
    if (c.loss === null) return `Υπόδειξη: η ΤΝ σχεδόν δεν εξέτασε αυτή την κίνηση· ${ai}.`;
    if (c.loss < 1) return "Υπόδειξη: σχεδόν τόσο καλή όσο η καλύτερη κίνηση της ΤΝ. Μπράβο.";
    return `Υπόδειξη: κατά την εκτίμηση της ΤΝ χάνει περίπου ${c.loss.toFixed(0)} πόντους σε σχέση με την καλύτερη κίνηση· ${ai}.`;
  }

  // 解析結果の手を画面用の dict にする（webplay._best_dict と同じ）
  function bestDict(pieceKind, o) {
    const [x, y] = C.xyOf(o.cell);
    return { x, y, t: eng.gTi[o.g], v: eng.gVi[o.g], piece: o.piece < 0 ? null : o.piece, kind: o.piece < 0 ? null : KIND_JA[pieceKind(o.g, o.piece)], by: o.by || null, late: !!o.late, reread: !!o.reread };
  }

  // ---- 対局（webplay.HumanGame と同じ） ------------------------------------
  // 山札は基本セットの71枚そのもの（並びだけ違う）でなければならない
  function checkDeck(deck) {
    const want = eng.shuffledDeck(0).slice().sort((a, b) => a - b).join();
    if (!Array.isArray(deck) || deck.map(Number).sort((a, b) => a - b).join() !== want) throw new Error("Η στοίβα δεν είναι τα 71 πλακίδια του βασικού παιχνιδιού");
    return deck.map(Number);
  }
  // 引いたタイルがどこにも置けないときの棋譜ログ（web/i18n/*/play_local.json に訳がある）
  const DISCARD_PREDRAW = "Το πλακίδιο που τραβήξατε από πριν δεν χωράει πουθενά, οπότε απορρίφθηκε και τραβήχτηκε άλλο";
  const DISCARD_DRAW = "Το πλακίδιο που τραβήχτηκε δεν χωράει πουθενά, οπότε απορρίφθηκε και τραβήχτηκε άλλο";
  const DEEP_FALLBACK = "Το Sharakussonne δεν μπόρεσε να τρέξει σε αυτή τη συσκευή, οπότε από εδώ και πέρα παίζει ο Κοέντο-κουν";
  const DEEP_FALLBACK_LITE = "Το Sharakussonne δεν μπόρεσε να τρέξει σε αυτή τη συσκευή, οπότε από εδώ και πέρα παίζει το Sharakussonne Lite";
  // 網の強さを動かせなかったときに替える強さ（シャラクソンヌ → Lite → 小江戸くん）と、棋譜の欄に出す1行。null なら替えられない
  async function fallbackOf(level) {
    if (level === "deep" && DATA.levels.lite && (await deepSupport()).lite) return { level: "lite", text: DEEP_FALLBACK_LITE };
    return DATA.levels.strong ? { level: "strong", text: DEEP_FALLBACK } : null;
  }
  // 棋譜の手として通すか。合法手のほかに、2026-12-06 より前のページが置かせていた農民の手（同じタイルの別のλιβάδιを経て、
  // 盤を回り込んで農民のいるλιβάδιに繋がる。docs/RULES.md「検証の状況」）も通す: じかに接するλιβάδιには誰もいない農民
  function recordedMoveOk(S, cell, g, piece) {
    const moves = eng.legalMoves(S), at = p => moves.some(m => m[0] === cell && m[1] === g && m[2] === p);
    if (at(piece)) return true;
    return piece >= 0 && piece < eng.npc[g] && eng.pkind[g * eng.P + piece] === 2 && at(-1)
      && S.sc[C.SC_SUP0 + S.sc[C.SC_PL]] > 0 && eng.fieldTouchFree(S, cell, g, piece);
  }

  class LocalGame {
    // deck を渡すと、その山札の並びで始める（棋譜と同じ山札で対局する。渡さなければ seed から作る）
    constructor(seed, humanSeat, level, name, coach, deck = null) {
      this.seed = seed;
      this.human_seat = humanSeat;
      this.level = level;
      this.name = name;
      this.coach = coach;
      this.fixedDeck = !!deck;
      this.deck = deck ? checkDeck(deck) : eng.shuffledDeck(seed);
      this.S = eng.newGame(this.deck);
      this.history = [];
      this.meeples = [];
      this.events = [];
      this.last_ai = null;
      this.last_coach = null;
      this.reviews = [];  // 初心者モードの採点の記録（終局の振り返り用）: { ply: その手の手数（1始まり）, loss, best }
      this.end_meeples = [];  // 終局直前に盤上にいたミープル（終局の得点内訳用）
      this.hint = null;  // 置く前のヒント
      this.hints = 0;
      this.undos = 0;
      this.snaps = [];  // Άνθρωπος間の各手の直前の状態（待った用）
      this.mid = 0;
      this.resigned = null;  // 投了した席（Άνθρωποςだけが投了できる）
    }

    // 終局したか（最後まで指したか、投了したか）
    isOver() { return !!this.S.sc[C.SC_OVER] || this.resigned !== null; }

    // 投了: Άνθρωποςの手番で、この対局をAIの勝ちとして終える。ここまでの手は棋譜に残る（再生・振り返り・棋譜の提供に使える）
    resign() {
      if (this.isOver()) throw new Error("Η παρτίδα έχει ήδη τελειώσει");
      if (this.S.sc[C.SC_PL] !== this.human_seat) throw new Error("Δεν είναι η σειρά σας");
      this.resigned = this.human_seat;
      this.end_meeples = this.meeples.slice();
      this.hint = null;
      this.events.push({ player: this.human_seat, text: "Εσείς: παραίτηση" });
    }

    pieceKind(g, piece) { return LIB[eng.gTi[g]].variants[eng.gVi[g]].pieces[piece].kind; }

    async humanMove(x, y, v, piece) {
      const S = this.S;
      if (this.isOver() || S.sc[C.SC_PL] !== this.human_seat) throw new Error("Δεν είναι η σειρά σας");
      const cell = C.cellOf(x, y), g = eng.vbase[S.sc[C.SC_CUR]] + v, p = piece === null ? -1 : piece;
      if (!eng.legalMoves(S).some(m => m[0] === cell && m[1] === g && m[2] === p)) throw new Error("Μη έγκυρη κίνηση");
      this.snaps.push({ n: this.history.length, meeples: this.meeples.slice(), events: this.events.slice(), last_ai: this.last_ai, last_coach: this.last_coach, mid: this.mid });
      this.last_ai = null;
      this.last_coach = null;
      this.hint = null;
      // コーチの解析（置く前の局面）とAIの返し手を同時に計算し始める
      const coachJob = this.coach ? compute({ kind: "analyze", deck: this.deck, history: this.history, played: [cell, g, p], seed: this.seed * 1000 + this.history.length, net: DATA.levels[this.level].net }) : null;
      this.play(cell, g, p);
      saveLive(this);  // AIが考えている間に閉じられても、自分の手は残す
      const aiJob = this.startAiJob();
      if (coachJob) {
        if (root.onInterimState) root.onInterimState(this.view()); // 解析を待たずに自分の手を見せる
        // 手はもう置いたので、解析が失敗してもAIの手番は進める（ヒントだけ出さない）
        this.setCoach(await coachJob.catch(() => null), [cell, g, p], this.history.length);
      }
      if (root.onInterimState) root.onInterimState(this.view());
      await this.advanceAi(aiJob);
    }

    // 採点: 解析の結果 opts とΆνθρωποςが指した手 [マス, 向きID, 断片]（ply 手目）から、おすすめの手と損を出して棋譜ログに書く
    setCoach(opts, [cell, g, p], ply) {
      const best = opts && opts[0];
      if (!best) return;
      this.last_coach = { best: bestDict((gg, pp) => this.pieceKind(gg, pp), best), loss: null, ply };
      const mine = opts.find(o => o.cell === cell && o.g === g && o.piece === p);
      if (mine) this.last_coach.loss = Math.round(Math.max(0, best.diff - mine.diff) * 10) / 10;
      this.reviews = this.reviews.filter(r => r.ply !== ply);  // 「深く読む」で出し直したときは置き換える
      this.reviews.push({ ply, loss: this.last_coach.loss, best: this.last_coach.best });
      this.events.push({ player: this.human_seat, text: coachText(this.last_coach), x: this.last_coach.best.x, y: this.last_coach.best.y, loss: this.last_coach.loss });  // loss: 棋譜の行に悪手・疑問手の印を付ける
    }

    // 「深く読む」の対象: 読み直しなしで出したおすすめ（置く前のヒントが先、無ければ直前の手の採点）。無ければ null
    deepTarget() {
      if (this.hint && this.hint.late) return "hint";
      return this.last_coach && this.last_coach.best.late && this.last_coach.ply ? "coach" : null;
    }
    // 「深く読む」: 対象のおすすめを、終盤の読み直しつきで出し直す（docs/PLAY_DEEP.md「深く読む」）
    async deepRead() {
      const target = this.deepTarget();
      if (!target) throw new Error("nothing to read deeper");
      if (target === "hint") return this.requestHint(true);
      const ply = this.last_coach.ply, played = this.history[ply - 1];
      this.setCoach(await compute({ kind: "analyze", deck: this.deck, history: this.history.slice(0, ply - 1), played, seed: this.seed * 1000 + ply - 1, reread: true }), played, ply);
    }

    // AIの手番なら、その手の計算を始めて { ply, promise } を返す
    startAiJob() {
      const S = this.S;
      if (S.sc[C.SC_OVER] || S.sc[C.SC_PL] === this.human_seat) return null;
      const ply = this.history.length;
      const job = { kind: "move", deck: this.deck, history: this.history, level: this.level, seed: (this.seed * 2 + 1 - this.human_seat) * 1000 + ply };
      // シャラクソンヌ・シャラクソンヌLite を動かせなかったら（網の計算に失敗した・止まった）、対局を止めずに小江戸くん（JS の「強い」）に替えて続ける。
      // 棋譜の強さも替える（2026-12-07 iPhone 16 で「エラーが多く動かない」: 失敗のたびに画面にエラーが出て対局が止まっていた）
      // シャラクソンヌが動かなければ Lite、Lite も動かなければ小江戸くん（2026-12-09 satou）
      const run = (j) => compute(j).catch(async err => {
        if (!DATA.levels[j.level].net) throw err;
        const fb = await fallbackOf(j.level);
        if (!fb) throw err;
        this.events.push({ player: 1 - this.human_seat, text: fb.text });
        this.level = fb.level;
        return run({ ...j, level: fb.level });
      });
      const promise = run(job);
      return { ply, promise };
    }

    // 待った: 直前の自分の手（とそれに続くAIの手）を取り消す。局面は山札と着手列から作り直す
    undo() {
      if (this.isOver()) throw new Error("Δεν γίνεται αναίρεση μετά το τέλος");
      const sn = this.snaps.pop();
      if (!sn) throw new Error("Δεν υπάρχει κίνηση για αναίρεση");
      this.history = this.history.slice(0, sn.n);
      this.S = eng.newGame(this.deck);
      for (const [cell, g, piece] of this.history) eng.applyMove(this.S, cell, g, piece);
      this.meeples = sn.meeples; this.events = sn.events; this.last_ai = sn.last_ai; this.last_coach = sn.last_coach; this.mid = sn.mid;
      this.reviews = this.reviews.filter(r => r.ply <= sn.n);
      this.hint = null;
      this.undos++;
      this.events.push({ player: this.human_seat, text: "Αναίρεση: πήρατε πίσω μία κίνηση" });
    }

    // 置く前のヒント: 今の局面でのAIの最善手（最強設定の解析。シャラクソンヌ・Lite と対局中ならそのAI）
    async requestHint(reread = false) {
      const S = this.S;
      if (this.isOver() || S.sc[C.SC_PL] !== this.human_seat) throw new Error("Δεν είναι η σειρά σας");
      const opts = await compute({ kind: "analyze", deck: this.deck, history: this.history, seed: this.seed * 1000 + 500 + this.history.length, net: DATA.levels[this.level].net, reread });
      this.hint = bestDict((g, p) => this.pieceKind(g, p), opts[0]);
      if (!reread) this.hints++;
    }

    async advanceAi(started) {
      const S = this.S;
      while (!S.sc[C.SC_OVER] && S.sc[C.SC_PL] !== this.human_seat) {
        const job = started && started.ply === this.history.length ? started : this.startAiJob();
        started = null;
        const m = await job.promise;
        // シャラクソンヌの手には、探索で比べた候補手から理由を添える（棋譜ログの「AIの考え」）
        const why = m.opts ? moveWhy(eng, C, S, m.opts, m) : null, who = S.sc[C.SC_PL];
        this.play(m[0], m[1], m[2]);
        const [x, y] = C.xyOf(m[0]);
        this.last_ai = { x, y };
        if (why) this.events.push({ player: who, text: `Σκέψη της ΤΝ: ${why}`, x, y, why: true });
      }
    }

    play(cell, g, piece) {
      const S = this.S, player = S.sc[C.SC_PL], before = [S.sc[C.SC_S0], S.sc[C.SC_S0 + 1]];
      const [x, y] = C.xyOf(cell), disc = S.sc[C.SC_DISC];
      eng.applyMove(S, cell, g, piece);
      this.history.push([cell, g, piece]);
      if (piece >= 0) this.meeples.push({ id: ++this.mid, x, y, piece, player });
      if (S.sc[C.SC_OVER]) this.end_meeples = this.meeples.slice();
      // 回収されたミープル（特徴が完成/終局処理された）を除く
      this.meeples = this.meeples.filter(m => eng.meepleAt(S, m.x, m.y, m.piece, m.player));
      const gain = S.sc[C.SC_S0 + player] - before[player], opp = S.sc[C.SC_S0 + 1 - player] - before[1 - player];
      const who = (this.rec && this.rec.ai_vs_ai) || this.edit ? (player === 0 ? "Πρώτος (κόκκινος)" : "Δεύτερος (μπλε)")  // AI同士の棋譜の再生
        : player !== this.human_seat ? "AI" : this.plays ? "Άνθρωπος" : "Εσείς";  // plays があれば棋譜の再生
      const put = piece >= 0 ? `ακόλουθος: ${KIND_JA[this.pieceKind(g, piece)]}` : "χωρίς ακόλουθο";
      let text = `${who}: τοποθέτησε πλακίδιο, ${put}`;
      if (gain || opp) text += ` / πόντοι ${who} +${gain}` + (opp ? ` αντίπαλος +${opp}` : "");
      this.events.push({ player, text, x, y, ply: this.history.length });  // ply: この手を指したあとの手数（読みの印を棋譜の行に付ける）
      // この手のあと次の手番のΆνθρωποςが引いたタイルが置けず、捨てて引き直した（公式ルール）ことを棋譜ログに出す。
      // Άνθρωποςの対局でΆνθρωποςのタイルなら先引き（AIの番の間に見せたタイル）が置けなくなったということ。終局の残りの捨て札は出さない
      if (S.sc[C.SC_DISC] > disc && !S.sc[C.SC_OVER] && !this.edit) {  // 入力中は次のタイルをまだ選んでいない
        const next = S.sc[C.SC_PL];
        this.events.push({ player: next, text: next === this.human_seat && !this.plays ? DISCARD_PREDRAW : DISCARD_DRAW });
      }
    }

    record() { return gameRecord(C, eng, DATA, this); }

    view() {
      const S = this.S, sc = S.sc, over = this.isOver();
      const placements = [];
      if (!over && sc[C.SC_PL] === this.human_seat) {
        const grouped = new Map();
        for (const [cell, g, piece] of eng.legalMoves(S)) {
          const key = cell + ":" + g;
          if (!grouped.has(key)) {
            const [x, y] = C.xyOf(cell);
            grouped.set(key, { x, y, v: eng.gVi[g], pieces: [] });
          }
          if (piece >= 0) grouped.get(key).pieces.push(piece);
        }
        placements.push(...grouped.values());
      }
      const remaining = LIB.map(() => 0);
      for (let i = sc[C.SC_DRAW]; i < C.NT - 1; i++) remaining[S.deck[i]]++;
      const board = [];
      for (let t = 0; t < sc[C.SC_N]; t++) {
        const [x, y] = C.xyOf(S.tcell[t]);
        board.push({ x, y, t: eng.gTi[S.tg[t]], v: eng.gVi[S.tg[t]] });
      }
      return {
        seed: this.seed,
        deck: this.fixedDeck ? Array.from(this.deck) : null,  // 棋譜の山札で始めた対局（同じ山札で再戦するときに使う）
        human_seat: this.human_seat,
        level: this.level,
        name: this.name,
        player: sc[C.SC_PL],
        over,
        resigned: this.resigned,  // 投了した席（null: 投了していない）
        saved: false,
        record: over ? this.record() : null,
        scores: [sc[C.SC_S0], sc[C.SC_S0 + 1]],
        projected: eng.projected(S),
        supply: [sc[C.SC_SUP0], sc[C.SC_SUP0 + 1]],
        deck_left: C.NT - 1 - sc[C.SC_DRAW],
        current: over ? null : sc[C.SC_CUR],
        // 先引き（ハウスルール）: AIの番の間、Άνθρωποςが次に引くタイル（山札の次の1枚）。AIの番で山札が残っているときだけ。
        // 相手には見せないので、AIの判断に入る情報は変わらない（AIも自分の次のタイルを伏せて持っているのと同じ）
        next: !over && sc[C.SC_PL] !== this.human_seat && sc[C.SC_DRAW] < C.NT - 1 ? S.deck[sc[C.SC_DRAW]] : null,
        remaining,
        board,
        meeples: this.meeples,
        end_meeples: over ? this.end_meeples : [],
        last_ai: this.last_ai,
        coach: this.coach,
        last_coach: this.last_coach,
        review: over && this.coach ? this.reviews : null,
        hint: this.hint,
        // deep_read: 「深く読む」を出せるとき、その見込みの秒数（まだ測れていなければ null）。無ければ null
        deep_read: this.deepTarget() ? { seconds: deepReadSeconds(this.deepTarget() === "hint" ? 3 : 4) } : null,
        can_undo: this.snaps.length > 0 && !over,
        events: this.events.slice(-40),
        placements,
        discarded: sc[C.SC_DISC],
      };
    }
  }

  // 勝敗の内訳の足し算（ReplayGame.breakdownStep）。bd[k] = { v, a }（k手目の前の一番良い手の値・指した手の値。手番側視点の点。
  // 値が出なかったら null）。Άνθρωπος（h）視点の { start, lossMe, lossOp, luck, fin, scores } を返す。4つを足すと fin（終局の点差）
  function splitMargin(bd, plays, deck, h) {
    const n = plays.length, W = eng.newGame(deck), movers = [];
    for (const m of plays) { movers.push(W.sc[C.SC_PL]); eng.applyMove(W, m[0], m[1], m[2]); }
    const sg = k => movers[k - 1] === h ? 1 : -1, fin = W.sc[C.SC_S0 + h] - W.sc[C.SC_S0 + 1 - h];
    // 値が出なかった局面は次の局面の見積もりで埋める（その手のミス・その間の運は 0 とみなす）
    const V = k => k > n ? fin : bd[k].v !== null ? sg(k) * bd[k].v : V(k + 1);
    const A = k => bd[k].v !== null && bd[k].a !== null ? sg(k) * bd[k].a : V(k + 1);
    let lossMe = 0, lossOp = 0, luck = 0;
    for (let k = 1; k <= n; k++) {
      const d = Math.max(0, sg(k) * (V(k) - A(k)));  // 手番側が失った点（0 以上。値の最大なので負にはならない）
      if (movers[k - 1] === h) lossMe += d; else lossOp += d;
      luck += V(k + 1) - V(k) + sg(k) * d;  // = V_{k+1} − A_k
    }
    const r1 = v => Math.round(v * 10) / 10;
    return { start: r1(V(1)), lossMe: r1(lossMe), lossOp: r1(lossOp), luck: r1(luck), fin, scores: [W.sc[C.SC_S0], W.sc[C.SC_S0 + 1]] };
  }

  // ---- 棋譜の再生（送ってもらった棋譜を一手ずつ見る。手は指せない） ----------------
  class ReplayGame extends LocalGame {
    constructor(rec) {
      // 送ったΆνθρωποςが入れたハンドルネーム（あれば）。再生リンクの棋譜は誰でも作れるので、HTML に効く記号・制御文字を落とし16文字まで
      const nm = rec && typeof rec.name === "string" ? Array.from(rec.name.replace(/[<>&"'`\p{C}]/gu, "").trim()).slice(0, 16).join("") : "";
      super(0, rec.human_seat === 1 ? 1 : 0, rec.level || "strong", nm, false);
      if (!rec || !Array.isArray(rec.deck) || !Array.isArray(rec.moves)) throw new Error("Η καταγραφή παρτίδας δεν έχει σωστή μορφή");
      this.rec = rec;
      this.deck = checkDeck(rec.deck);
      // 山札と指し手を内部の手（マス・向きID・断片）にし、ルールどおりか確かめる
      const S = eng.newGame(this.deck);
      this.plays = rec.moves.map(([x, y, v, p], k) => {
        if (S.sc[C.SC_OVER]) throw new Error(`Κίνηση ${k + 1}: η παρτίδα έχει ήδη τελειώσει`);
        const cell = C.cellOf(x, y), g = eng.vbase[S.sc[C.SC_CUR]] + v, piece = p === null || p < 0 ? -1 : p;
        if (!recordedMoveOk(S, cell, g, piece)) throw new Error(`Η κίνηση ${k + 1} δεν είναι έγκυρη`);
        eng.applyMove(S, cell, g, piece);
        return [cell, g, piece];
      });
      this.complete = !!S.sc[C.SC_OVER];  // 終局まである棋譜（勝敗の内訳を出せる）
      // 形勢の線: 各手数で「今終わったら」の見込みの点差（Άνθρωπος − AI）
      const S2 = eng.newGame(this.deck), h = this.human_seat, curve = [];
      const diff = () => { const p = eng.projected(S2); return p[h] - p[1 - h]; };
      curve.push(diff());
      for (const [cell, g, piece] of this.plays) { eng.applyMove(S2, cell, g, piece); curve.push(diff()); }
      this.curve = curve;
      this.analysis = {};  // 手数 → その手の採点（AIの最善手と何点損したか）
      // 初心者モードで指した対局は、対局中の採点（reviews）をそのまま使う（振り返りの悪手の印がすぐ出る・調べ直さない）
      for (const r of Array.isArray(rec.reviews) ? rec.reviews : []) {
        if (r && r.best && r.ply >= 1 && r.ply <= this.plays.length && (r.loss === null || typeof r.loss === "number")) this.analysis[r.ply] = { human: true, best: r.best, loss: r.loss };
      }
      this.ply = 0;
      this.goto(0);
    }
    // ply 手目（1始まり）を、その手の直前の局面で解析して採点する（初心者モードと同じ。最強設定、網のAIを使っている端末ではそのAI）
    async analyze(ply, reread = false) {
      ply = ply | 0;
      if (ply < 1 || ply > this.plays.length || (this.analysis[ply] && !reread)) return;
      const [cell, g, piece] = this.plays[ply - 1];
      const opts = await compute({ kind: "analyze", deck: this.deck, history: this.plays.slice(0, ply - 1), played: [cell, g, piece], seed: 7000 + ply, reread });
      const best = opts[0], mine = opts.find(o => o.cell === cell && o.g === g && o.piece === piece);
      const S = eng.newGame(this.deck);
      for (const m of this.plays.slice(0, ply - 1)) eng.applyMove(S, m[0], m[1], m[2]);
      const loss = mine ? Math.round(Math.max(0, best.diff - mine.diff) * 10) / 10 : null;
      this.analysis[ply] = {
        human: S.sc[C.SC_PL] === this.human_seat,
        best: bestDict((gg, p) => this.pieceKind(gg, p), best),
        loss,
        // 最善とほぼ同じ手には、なぜその手か（下の moveWhy）を添える
        why: loss !== null && loss < 1 ? moveWhy(eng, C, S, opts, [cell, g, piece]) : null,
      };
    }
    // 勝敗の内訳（AlphaMeeple Zero・宝石の煌きラボなどにある「運か腕か」の考え方を、点差でやる）。
    // 全部の手を採点し、終局の点差（Άνθρωπος − 相手）を「先手と最初のタイル」「Άνθρωποςのミス」「相手のミス」「引きの運」に分ける。
    // V_k = k手目の前の見積もり（一番良い手の値）、A_k = k手目に指した手の値（手番側の視点。下でΆνθρωποςの視点に直す）とすると
    //   点差 = V_1 + Σ(A_k − V_k) + Σ(V_{k+1} − A_k) + (終局の点差 − A_n)
    // で、2つ目が各手のミス（最善手との差。手番ごとに分ける）、3つ目以降が引いたタイルの良し悪し（運）。足すと必ず点差に戻る。
    // 採点は1手ごとの「AIの評価」（this.analysis。端末によってシャラクソンヌ・Lite・小江戸くん、探索のぶれあり）とは別に、
    // いつも moveValues（乱数を使わない2手読み、単位は点）でする。探索の値は勝率を scale·atanh で点に直したもので、
    // 勝ち負けがはっきりした局面ほど小さな勝率の差が大きな点に化け、各手の「最善 − 指した手」は探索のぶれで必ず＋に寄るため、
    // 70手足すとAIのミスが数十〜百点にふくらんだ（2026-12-09、同じ対局で小江戸くん +36・シャラクソンヌ +122）。
    // 1回に1手だけ採点して進み具合を返す（画面が「n/全手」を出し、全部済むと result）。投了・途中の棋譜は出さない（null）
    async breakdownStep() {
      const n = this.plays.length, S = eng.newGame(this.deck);
      for (const m of this.plays) eng.applyMove(S, m[0], m[1], m[2]);
      if (!S.sc[C.SC_OVER] || !n) return { done: 0, total: n, result: null, unavailable: true };
      if (!this.bd) this.bd = [];
      for (let k = 1; k <= n; k++) {
        if (this.bd[k]) continue;
        const r = await compute({ kind: "value", deck: this.deck, history: this.plays.slice(0, k - 1), played: this.plays[k - 1] });
        this.bd[k] = { v: r.v, a: r.a };
        return { done: k, total: n, result: null };
      }
      return { done: n, total: n, result: splitMargin(this.bd, this.plays, this.deck, this.human_seat) };
    }
    deepTarget() {
      const a = this.analysis[this.ply];
      return a && a.best.late ? "replay" : null;
    }
    async deepRead() {
      if (!this.deepTarget()) throw new Error("nothing to read deeper");
      await this.analyze(this.ply, true);
    }
    goto(ply) {
      ply = Math.max(0, Math.min(this.plays.length, ply | 0));
      this.S = eng.newGame(this.deck);
      this.history = []; this.meeples = []; this.events = []; this.end_meeples = []; this.mid = 0; this.last_ai = null;
      for (let k = 0; k < ply; k++) {
        const [cell, g, piece] = this.plays[k], who = this.S.sc[C.SC_PL];
        this.play(cell, g, piece);
        const [x, y] = C.xyOf(cell);
        this.last_ai = who !== this.human_seat ? { x, y } : null;
        this.last_who = who;
      }
      this.ply = ply;
    }
    view() {
      const v = super.view();
      v.placements = [];
      v.record = null;
      v.can_undo = false;
      const last = this.ply ? C.xyOf(this.plays[this.ply - 1][0]) : null;
      const a = this.analysis[this.ply] || null;
      // ava: AI同士の棋譜（ai_vs_ai。ページはΆνθρωπος・AIでなく先手・後手と呼ぶ）
      v.next = null;  // 再生では先引きを出さない
      // bad: 採点が済んだ手のうち損の大きい手（手数・損・Άνθρωποςの手か）。形勢グラフの印と「次の悪手へ」に使う
      const bad = Object.entries(this.analysis).filter(([, x]) => x.loss !== null && x.loss >= 5).map(([k, x]) => ({ ply: +k, loss: x.loss, human: x.human })).sort((p, q) => p.ply - q.ply);
      v.replay = { ply: this.ply, total: this.plays.length, resigned: this.rec.resigned === 0 || this.rec.resigned === 1 ? this.rec.resigned : null, last: last && { x: last[0], y: last[1], p: this.last_who }, curve: this.curve, analysis: a, ava: !!this.rec.ai_vs_ai, bad, complete: this.complete };
      v.last_coach = a && (a.loss === null || a.loss >= 1) ? { best: a.best, loss: a.loss, human: a.human } : null;
      return v;
    }
  }

  // ---- 対局の入力（BGA や盤で遊んだ対局を一手ずつ並べ、AIに聞く。docs/PLAY_DEEP.md「対局の入力」） ----
  // 両方の手をΆνθρωποςが置く。手番ごとに、そのとき引いたタイルを残りのタイルから選ぶ（選んだ順に山札の頭へ並べる）。
  // AIは山札の並びを見ず残りの枚数だけで読むので、選ばれていない残りの並びはAIの答えに影響しない。
  // 「ヒント」で今の局面のAIの最善手、「振り返る」で入力した手を棋譜の再生（ReplayGame）にして一手ずつ採点する
  const EDIT_KEY = "cc_edit_game";
  const FULL_BAG = () => eng.shuffledDeck(0).slice().sort((a, b) => a - b);
  class EditGame extends LocalGame {
    constructor() {
      super(0, 0, "strong", "", false);
      this.edit = true;
      this.seat = 0;  // 盤の下の札の並び（先手を左）。手番は両方ともΆνθρωπος
      this.picked = [];  // 手番ごとに選んだタイル（picked[k] が k 手目のタイル）
      this.setDeck();
    }
    needPick() { return !this.S.sc[C.SC_OVER] && this.picked.length <= this.history.length; }
    // 選んだタイルを頭に、残りをその後ろに並べた山札で、局面を作り直す（それまでの手は変わらない）
    setDeck() {
      const rest = FULL_BAG();
      for (const t of this.picked) rest.splice(rest.indexOf(t), 1);
      this.deck = this.picked.concat(rest);
      this.S = eng.newGame(this.deck);
      for (const [cell, g, piece] of this.history) eng.applyMove(this.S, cell, g, piece);
      this.human_seat = this.S.sc[C.SC_PL];
    }
    // 今の手番で引いたタイルを選ぶ。残りに無いタイル・今の盤に置けないタイルは選べない
    pick(t) {
      t = Number(t);
      const k = this.history.length, old = this.picked;
      if (this.S.sc[C.SC_OVER]) throw new Error("Η παρτίδα έχει ήδη εισαχθεί ολόκληρη");
      const left = FULL_BAG();
      for (const u of old.slice(0, k)) left.splice(left.indexOf(u), 1);
      if (!left.includes(t)) throw new Error("Δεν έμειναν πλακίδια αυτού του είδους");
      this.picked = old.slice(0, k).concat([t]);
      this.setDeck();
      if (this.S.sc[C.SC_CUR] !== t || this.S.sc[C.SC_DRAW] !== k + 1) {
        this.picked = old; this.setDeck();
        throw new Error("Αυτό το πλακίδιο δεν χωράει πουθενά στο ταμπλό");
      }
      this.hint = null;
      saveEdit(this);
    }
    async humanMove(x, y, v, piece) {
      if (this.needPick()) throw new Error("Επιλέξτε πρώτα το πλακίδιο που τραβήχτηκε");
      this.human_seat = this.S.sc[C.SC_PL];
      await super.humanMove(x, y, v, piece);
      this.human_seat = this.S.sc[C.SC_PL];
      saveEdit(this);
    }
    startAiJob() { return null; }
    async advanceAi() { /* 両方の手をΆνθρωποςが置く */ }
    async requestHint() {
      if (this.needPick()) throw new Error("Επιλέξτε πρώτα το πλακίδιο που τραβήχτηκε");
      await super.requestHint();
      saveEdit(this);
    }
    // 1手戻す（終局後も戻せる）。戻した手のタイルは選んだまま残す（同じタイルで置き直せる）
    undo() {
      if (!this.history.length) throw new Error("Δεν υπάρχει κίνηση για αναίρεση");
      this.history.pop();
      this.snaps.pop();
      this.setDeck();
      this.meeples = []; this.mid = 0;
      const S = eng.newGame(this.deck);
      for (const [cell, g, piece] of this.history) {
        const player = S.sc[C.SC_PL], [x, y] = C.xyOf(cell);
        eng.applyMove(S, cell, g, piece);
        if (piece >= 0) this.meeples.push({ id: ++this.mid, x, y, piece, player });
        this.meeples = this.meeples.filter(m => eng.meepleAt(S, m.x, m.y, m.piece, m.player));
      }
      this.events = this.events.filter(e => e.ply === undefined || e.ply <= this.history.length);
      this.end_meeples = [];
      this.hint = null;
      this.last_ai = null;
      saveEdit(this);
    }
    record() {
      return Object.assign(gameRecord(C, eng, DATA, this), { human_seat: this.seat, ai: null, coach: false, hints: 0, undos: 0, ai_vs_ai: true, entered: true });
    }
    view() {
      const v = super.view(), pick = this.needPick(), k = this.history.length;
      if (pick) { v.current = null; v.placements = []; }
      // 残りのタイル（選んだぶんを除く。選ぶ前は今の手番のぶんも残りに数える）
      const left = FULL_BAG();
      for (const u of this.picked.slice(0, pick ? k : k + 1)) left.splice(left.indexOf(u), 1);
      v.remaining = LIB.map(() => 0);
      for (const t of left) v.remaining[t]++;
      v.deck_left = left.length;
      v.human_seat = this.seat;
      v.record = null;
      v.next = null;
      v.can_undo = k > 0;
      v.edit = { pick, ply: k };
      return v;
    }
  }
  function saveEdit(g) {
    if (g.loading) return;
    try { root.localStorage.setItem(EDIT_KEY, JSON.stringify({ v: 1, picked: g.picked, moves: g.history })); } catch (err) { /* 保存できなくても続ける */ }
  }
  function restoreEdit() {
    let s;
    try { s = JSON.parse(root.localStorage.getItem(EDIT_KEY) || "null"); } catch (err) { return null; }
    if (!s || s.v !== 1 || !Array.isArray(s.picked) || !Array.isArray(s.moves)) return null;
    try {
      const g = new EditGame();
      g.loading = true;
      for (const [k, m] of s.moves.entries()) {
        g.pick(s.picked[k]);
        const [cell, gi, piece] = m.map(Number);
        if (!recordedMoveOk(g.S, cell, gi, piece)) throw new Error("bad move");
        g.snaps.push({ n: g.history.length });
        g.play(cell, gi, piece);
        g.human_seat = g.S.sc[C.SC_PL];
      }
      if (s.picked.length > s.moves.length) g.pick(s.picked[s.moves.length]);
      g.loading = false;
      return g;
    } catch (err) {
      return null;  // 作り直せない記録は使わない（消さずに残す）
    }
  }

  // ---- 途中の対局をこのブラウザに残す ----------------------------------------
  // スマホでは別のアプリに切り替えただけでタブが読み込み直されることがあり、残さないと対局が最初から消える。
  // 山札は seed で決まるので、設定と着手列だけを残し、開き直したら同じ手を順に置いて作り直す（待ったも続けて使える）。
  const LIVE_KEY = "cc_live_game";
  function saveLive(g) {
    try {
      if (!g || g instanceof ReplayGame || g instanceof EditGame) return;
      root.localStorage.setItem(LIVE_KEY, JSON.stringify({
        v: 1, seed: g.seed, deck: g.fixedDeck ? Array.from(g.deck) : null, human_seat: g.human_seat, level: g.level, name: g.name, coach: g.coach,
        hints: g.hints, undos: g.undos, moves: g.history, reviews: g.reviews, resigned: g.resigned,
      }));
    } catch (err) { /* 保存できなくても対局は続ける */ }
  }
  // このブラウザに残した途中の対局を読み込む（AIの手番で閉じられていたら、AIの手を進める）
  async function loadLive() {
    let g = restoreLive();
    // その強さの網を使えない端末（途中で落ちた端末を含む）では、途中の対局を小江戸くんで続ける
    while (g && DATA.levels[g.level].net && !(await deepSupport())[DATA.levels[g.level].net]) {
      const fb = await fallbackOf(g.level);
      if (!fb) { g = null; break; }
      g.level = fb.level;
      g.events.push({ player: 1 - g.human_seat, text: fb.text });
    }
    if (g && !g.isOver() && g.S.sc[C.SC_PL] !== g.human_seat) { await g.advanceAi(); saveLive(g); }
    return g;
  }
  function restoreLive() {
    let s;
    try { s = JSON.parse(root.localStorage.getItem(LIVE_KEY) || "null"); } catch (err) { return null; }
    if (!s || s.v !== 1 || !Array.isArray(s.moves) || !DATA.levels[s.level]) return null;
    try {
      const g = new LocalGame(Number(s.seed), s.human_seat === 1 ? 1 : 0, s.level, String(s.name || "").slice(0, 40), !!s.coach, Array.isArray(s.deck) ? s.deck : null);
      for (const m of s.moves) {
        const [cell, gi, piece] = m.map(Number), S = g.S, who = S.sc[C.SC_PL];
        if (S.sc[C.SC_OVER] || !recordedMoveOk(S, cell, gi, piece)) throw new Error("bad move");
        if (who === g.human_seat) g.snaps.push({ n: g.history.length, meeples: g.meeples.slice(), events: g.events.slice(), last_ai: g.last_ai, last_coach: null, mid: g.mid });
        g.play(cell, gi, piece);
        const [x, y] = C.xyOf(cell);
        g.last_ai = who !== g.human_seat ? { x, y } : null;
      }
      g.hints = s.hints | 0; g.undos = s.undos | 0;
      if ((s.resigned === 0 || s.resigned === 1) && !g.S.sc[C.SC_OVER]) { g.resigned = s.resigned; g.end_meeples = g.meeples.slice(); }
      // 振り返り用の採点（古い記録には無い）。今の盤より先の手の採点は捨てる
      if (Array.isArray(s.reviews)) g.reviews = s.reviews.filter(r => r && r.ply >= 1 && r.ply <= g.history.length && r.best && (r.loss === null || typeof r.loss === "number"));
      return g;
    } catch (err) {
      // ルールや山札の作り方が変わって作り直せない記録は捨てる
      try { root.localStorage.removeItem(LIVE_KEY); } catch (e) { /* 何もしない */ }
      return null;
    }
  }

  // ---- AIの読み（シャラクソンヌの網が見た局面: 勝率・予測点差・地物の帰属。docs/PLAY_DEEP.md「AIの読み」） ----
  // 画面（web/play.html）は「AIの読み」を押したときだけ使う。網の計算はシャラクソンヌの Worker（探索なしで1回）。
  // 読みは対局ごとに手数で覚え（g.reads）、推移のグラフにも使う。ローカルサーバー版（play_human.py）には無い
  // 着手列の印（待ったで別の手を指したら、その先の読みは使わない）
  const histOf = (g, ply) => (g instanceof ReplayGame ? g.plays : g.history).slice(0, ply);
  const sigOf = hist => hist.map(m => m.join(",")).join(";");
  function readAt(g, ply) {
    if (!g.reads) g.reads = new Map();
    const hist = histOf(g, ply), sig = sigOf(hist);
    if (!g.reads.has(sig)) {
      // Άνθρωποςが指した直後の局面は、次に引くタイルで平均した勝率（after）も読む（手の良し悪しの印に使う。docs/PLAY_DEEP.md「AIの読み」）
      const after = ply > 0 && (ply - 1) % 2 === g.human_seat;
      const p = deepCompute("deep", { kind: "read", deck: Array.from(g.deck), history: hist, seed: 0, after }), e = { ply, p, r: undefined };
      g.reads.set(sig, e);
      p.then(r => { e.r = r; }, () => g.reads.delete(sig));
    }
    return g.reads.get(sig).p;
  }
  const plyOf = g => g instanceof ReplayGame ? g.ply : g.history.length;
  root.DEEP_READ = {
    // この端末で読めるか（網があり、WebGPU が使える）
    available: async () => (await deepSupport()).deep,  // 読みはシャラクソンヌだけ（Lite の値を「シャラクソンヌが見た勝率」として出さない）
    // 今の盤面の読み。{ ply, read: deep_player.mjs の read の結果（終局は null） }。対局が無ければ null
    async now() {
      const g = game;
      if (!g) return null;
      const ply = plyOf(g);
      // 対局中は、AIの返し手まで済んだ局面が届くので、Άνθρωποςの直前の手の前後の局面も読んでおく（手の良し悪しの印に要る）
      const q = ply - ((ply - 1 - g.human_seat) % 2 + 2) % 2;  // Άνθρωποςが最後に指した手のあとの手数（ply 以下）
      const now = readAt(g, ply), extra = q > 0 ? [readAt(g, q - 1), readAt(g, q)] : [];  // 今の局面を先に読む
      const read = await now;
      await Promise.all(extra);
      return { ply, read };
    },
    // 読み終えた手数ごとの { ply, win, diff, after }（推移のグラフと手の良し悪しの印用。after はΆνθρωποςの手の直後で、次に引くタイルで平均した先手の勝率）。再生中に onEach を渡すと、全手を順に読み、1手読むごとに onEach を呼ぶ
    async curve(onEach) {
      const g = game;
      if (!g) return [];
      if (g instanceof ReplayGame && onEach) {
        for (let k = 0; k <= g.plays.length && g === game; k++) { await readAt(g, k); onEach(); }
      }
      return readsOf(g);
    },
  };
  // 計算中の読みは待たずに、読み終えたものだけを返す（待つと、再生中に次々と足される読みを追いかけて終わらない）
  function readsOf(g) {
    const out = [], cur = sigOf(histOf(g, g instanceof ReplayGame ? g.plays.length : plyOf(g)));
    for (const [sig, { ply, r }] of g.reads || []) {
      if (sig && cur !== sig && !cur.startsWith(sig + ";")) continue;  // 待ったで戻して別の手を指した先の読み
      if (r) out.push({ ply, win: r.win, diff: r.diff, after: r.after === undefined ? null : r.after });
    }
    return out.sort((a, b) => a.ply - b.ply);
  }
  root.DEEP_READ.done = () => game ? readsOf(game) : [];

  // ---- web/play.html からの問い合わせ（scripts/play_human.py の API と同じ形） ----
  let game = null, live = null, editBack = null;  // live: 再生を開く前の対局（再生を終えたら戻す）、editBack: 振り返りを開く前の入力
  root.COACH_BY = byText;  // 再生の採点の説明（web/play.html の replayNote）も同じ言い方にする
  root.LOCAL_API = async function (path, body) {
    if (path === "/api/tiles") {
      const levels = {};
      for (const [k, v] of Object.entries(DATA.levels)) levels[k] = v.label;
      // unavailable: この端末では選べない強さと、選択肢に添える理由
      const unavailable = {};
      // icons: アイコンの場所（強さの名前と、Άνθρωπος "human"。docs/PLAY_DEEP.md「アイコンと名前」）
      const icons = {};
      const sup = await deepSupport();
      for (const net of ["deep", "lite"]) {
        if (!DATA.levels[net]) continue;
        if (!sup[net]) unavailable[net] = deepBlock[net] ? " (μη διαθέσιμη σε αυτή τη συσκευή: δεν αρκεί η μνήμη)" : " (μη διαθέσιμη σε αυτή τη συσκευή)";
        icons[net] = DATA.levels.deep.deep.base + deepConfig(net).icon;
      }
      if (DATA.levels.deep) {
        const d = DATA.levels.deep.deep;
        for (const [who, file] of d.icons) icons[who] = d.base + file;
      }
      return { tiles: LIB, levels, unavailable, icons };
    }
    if (path === "/api/state") {
      if (!game) game = await loadLive();
      return game ? game.view() : null;
    }
    if (path === "/api/new") {
      if (!DATA.levels[body.level]) throw new Error("Άγνωστη δύναμη");
      // 開いている間に一度動かせなかった網（と、落ちた端末として止めている網）の強さは、次の対局も止めずに小江戸くんで始める（同じ設定で再戦したとき）
      const net = DATA.levels[body.level].net;
      let level = body.level;
      const notes = [];
      while (DATA.levels[level].net && (NETS[DATA.levels[level].net].dead || deepBlock[DATA.levels[level].net])) {
        const fb = await fallbackOf(level);
        if (!fb) break;
        level = fb.level; notes.push(fb.text);
      }
      if (net && level === body.level && !(await deepSupport())[net]) throw new Error("Η Sharakussonne δεν είναι διαθέσιμη σε αυτή τη συσκευή");
      editBack = null;
      game = new LocalGame(Number(body.seed), Number(body.human_seat), level, String(body.name || "").slice(0, 40), !!body.coach, Array.isArray(body.deck) ? body.deck : null);
      for (const text of notes) game.events.push({ player: 1 - game.human_seat, text });
      await game.advanceAi();
      saveLive(game);
      return game.view();
    }
    if (path === "/api/move") {
      if (!game) throw new Error("Δεν υπάρχει παρτίδα σε εξέλιξη");
      const g = game;
      try { await g.humanMove(Number(body.x), Number(body.y), Number(body.variant), body.piece === null || body.piece === undefined ? null : Number(body.piece)); }
      finally { saveLive(g); }
      return g.view();
    }
    if (path === "/api/edit_new") {
      // 入力を始める（resume なら、このブラウザに残した入力の続きから）。途中の対局は裏に取っておく
      if (!(game instanceof ReplayGame) && !(game instanceof EditGame)) live = game || await loadLive();
      game = (body && body.resume && restoreEdit()) || new EditGame();
      saveEdit(game);
      return game.view();
    }
    if (path === "/api/edit_pick") {
      if (!(game instanceof EditGame)) throw new Error("Δεν γίνεται εισαγωγή παρτίδας");
      game.pick(body.tile);
      return game.view();
    }
    if (path === "/api/edit_record") {
      if (!(game instanceof EditGame)) throw new Error("Δεν γίνεται εισαγωγή παρτίδας");
      return game.record();
    }
    if (path === "/api/edit_close") {
      if (game instanceof EditGame) game = live;
      return game ? game.view() : null;
    }
    if (path === "/api/replay") {
      const rg = new ReplayGame(body.record);
      // 再生リンクを開いてページを始めたときも、このブラウザに残した途中の対局を裏に取っておく（再生を終えると戻る）。
      // 入力中に「振り返る」で開いたときは、再生を終えると入力に戻る
      if (game instanceof EditGame) editBack = game;
      else if (!(game instanceof ReplayGame)) { live = game || await loadLive(); editBack = null; }
      game = rg;
      if (body.ply !== undefined) game.goto(Number(body.ply));
      // live_kept: 裏に途中の対局がある（ページ側は「新しい対局」で消える注意を出す）
      return Object.assign(game.view(), { live_kept: !!(live && !live.isOver()) });
    }
    if (path === "/api/replay_goto") {
      if (!(game instanceof ReplayGame)) throw new Error("Δεν είναι ανοιχτή καμία καταγραφή");
      game.goto(Number(body.ply));
      return game.view();
    }
    if (path === "/api/replay_analyze") {
      if (!(game instanceof ReplayGame)) throw new Error("Δεν είναι ανοιχτή καμία καταγραφή");
      const g = game;
      await g.analyze(Number(body.ply));
      return g === game ? g.view() : null;
    }
    if (path === "/api/replay_breakdown") {
      if (!(game instanceof ReplayGame)) throw new Error("Δεν είναι ανοιχτή καμία καταγραφή");
      return game.breakdownStep();
    }
    if (path === "/api/replay_close") {
      if (game instanceof ReplayGame) { game = editBack || live; editBack = null; }
      return game ? game.view() : null;
    }
    if (path === "/api/deep_read") {
      if (!game) throw new Error("Δεν υπάρχει παρτίδα σε εξέλιξη");
      const g = game;
      try { await g.deepRead(); } catch (err) { /* やめた・失敗した: おすすめは元のまま */ }
      if (g === game && !(g instanceof ReplayGame)) saveLive(g);
      return g === game ? g.view() : null;
    }
    if (path === "/api/deep_stop") {
      deepStop();
      return null;
    }
    if (path === "/api/resign") {
      if (!game || game instanceof ReplayGame || game instanceof EditGame) throw new Error("Δεν υπάρχει παρτίδα σε εξέλιξη");
      game.resign();
      saveLive(game);
      return game.view();
    }
    if (path === "/api/undo" || path === "/api/hint") {
      if (!game) throw new Error("Δεν υπάρχει παρτίδα σε εξέλιξη");
      if (path === "/api/undo") game.undo();
      else await game.requestHint();
      saveLive(game);  // 入力（EditGame）は自分で残す
      return game.view();
    }
    throw new Error("not found");
  };
})(typeof self !== "undefined" ? self : this);
