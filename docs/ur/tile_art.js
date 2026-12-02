// タイルの絵と形（対戦ページとクイズで共通）。
// 形（都市の輪郭・城壁の線・曲がり道・ミープルの位置）もここだけで決め、各ページはこれを使う。
// 見た目を変えるときは scripts/board_svg.py（解説ページの図）も同じ色・形に合わせる（tests/test_tile_art.py が確かめる）。
//
// 見やすさの決まり（2026-11 利用者の声「2辺の都市が見づらい」から）:
// - 1つにつながった都市は大きく（隣り合う2辺なら角をふくらませる）、別々の都市は細い弧にして間に草原を見せる。
// - ただし同じタイルに道があるときは、隣り合う2辺の都市を角へ引っこめ、道との間の草原を太く見せる（城壁が道に触れると草原が切れて見える）。
// - 城壁は草原との境だけに描く（タイルの継ぎ目に壁を描かない＝隣のタイルとつながった都市が1つに見える）。
// - 小さい画面（スマホ36px）でも潰れないよう、細かい模様は描かず、道は太く濃く、修道院は大きく。
(function (root) {
  "use strict";
  const COL = {
    fieldHi: "#9fcf78", fieldLo: "#78ad5a",
    roadEdge: "#5e4a2e", road: "#fbf0d0", hub: "#c9b07a",
    wall: "#5a3a22", wallStone: "#c9b9a0", cityHi: "#f3cf8e", cityLo: "#e2a865", shade: "rgba(95,55,25,.16)",
    shield: "#2f5fb5", shieldMark: "#ffd75e",
    garden: "#b4dd8f", chapel: "#f3ead6", roof: "#b8463a", border: "rgba(30,25,10,.3)",
  };

  // ---------- 形（一辺1の座標） ----------
  const EM = [[.5,0],[1,.5],[.5,1],[0,.5]];            // 辺の中点 N,E,S,W
  const CORNER = [[0,0],[1,0],[1,1],[0,1]];           // 辺 s は CORNER[s] → CORNER[s+1]

  // P→Q の3次ベジェを17点に（制御点は P→Q の 44.5%・55.5% の位置を n の向きに h ずらす）
  function bend(P, Q, h, n) {
    const d = [Q[0]-P[0], Q[1]-P[1]];
    const c1 = [P[0] + d[0]*.445 + n[0]*h, P[1] + d[1]*.445 + n[1]*h];
    const c2 = [P[0] + d[0]*.555 + n[0]*h, P[1] + d[1]*.555 + n[1]*h];
    const pts = [];
    for (let i = 0; i <= 16; i++) {
      const t = i/16, u = 1 - t, a = u*u*u, b = 3*u*u*t, c = 3*u*t*t, e = t*t*t;
      pts.push([a*P[0] + b*c1[0] + c*c2[0] + e*Q[0], a*P[1] + b*c1[1] + c*c2[1] + e*Q[1]]);
    }
    return pts;
  }

  // 都市1つの輪郭（多角形1つの配列で返す）。shape.walls = 草原との境の線（城壁を描く所）。withRoad = 同じタイルに道がある
  function cityShapes(sides, withRoad) {
    const S = new Set(sides), n = sides.length;
    if (n >= 4) { const p = CORNER.map(q => q.slice()); p.walls = []; return [p]; }
    const start = sides.find(s => !S.has((s + 3) % 4));
    const poly = [CORNER[start]], walls = [];
    let s = start, done = 0;
    while (done < 4) {
      if (S.has(s)) { poly.push(CORNER[(s + 1) % 4]); s = (s + 1) % 4; done++; continue; }
      let e = s, gap = 0;
      while (!S.has(e)) { e = (e + 1) % 4; gap++; }   // 草原の辺 s..e-1
      const P = CORNER[s], Q = CORNER[e];
      let v, h;
      if (gap === 2) { const k = CORNER[(e + 1) % 4]; v = [k[0]-.5, k[1]-.5]; h = withRoad ? .12 : -.13; }  // 隣り合う2辺: 道がなければ草原の側へふくらませて大きく、道があれば角へ引っこめる
      else { v = [.5 - (P[0]+Q[0])/2, .5 - (P[1]+Q[1])/2]; h = gap === 3 ? .373 : (n === 3 ? .33 : .27); }
      const L = Math.hypot(v[0], v[1]), w = bend(P, Q, h, [v[0]/L, v[1]/L]);
      walls.push(w);
      for (const q of w.slice(1)) poly.push(q);
      s = e; done += gap;
    }
    poly.pop();  // 最後の点は始点と同じ
    poly.walls = walls;
    return [poly];
  }

  // 都市のミープルの位置（盾は shieldAnchor で角に寄せる。隣り合う2辺はミープルを中心寄りにして角の盾を空ける）
  function cityAnchor(sides, withRoad) {
    const n = sides.length;
    if (n === 1) return [[.5,.13],[.87,.5],[.5,.87],[.13,.5]][sides[0]];
    if (n >= 4 || (n === 2 && Math.abs(sides[0] - sides[1]) === 2)) return [.5, .5];
    if (n === 2) { const k = [0,1,2,3].find(c => sides.includes(c) && sides.includes((c + 3) % 4)); const f = withRoad ? .36 : .32; return [.5 + (CORNER[k][0]-.5)*f, .5 + (CORNER[k][1]-.5)*f]; }
    const miss = [0,1,2,3].find(c => !sides.includes(c)), e = EM[miss];
    return [.5 - (e[0]-.5)*.2, .5 - (e[1]-.5)*.2];
  }

  // 盾の位置: ミープル（cityAnchor）と重ならないよう、都市の中の角に寄せる（2026-12 satou「ミープルが乗ると盾が見えない」）
  function shieldAnchor(sides, withRoad) {
    const n = sides.length, corner = c => [c[0] < .5 ? .13 : .87, c[1] < .5 ? .135 : .84];
    if (n >= 4) return corner(CORNER[0]);
    if (n === 3) { const miss = [0,1,2,3].find(c => !sides.includes(c)); return corner(CORNER[(miss + 2) % 4]); }
    if (n === 2 && Math.abs(sides[0] - sides[1]) !== 2) return corner(CORNER[[0,1,2,3].find(c => sides.includes(c) && sides.includes((c + 3) % 4))]);
    if (n === 2) { const e = EM[sides[0]]; return [.5 + (e[0] - .5)*.7, .5 + (e[1] - .5)*.7]; }
    return cityAnchor(sides, withRoad);
  }

  // 道の線（点の並び）。曲がり道はなめらかな弧、まっすぐな道は中心を通る、行き止まり（3本以上）は中心の手前で止める
  function roadLine(sides, nroads) {
    const a = EM[sides[0]];
    if (sides.length >= 2) {
      const b = EM[sides[1]];
      if ((sides[0] + sides[1]) % 2 === 0) return [a, [.5,.5], b];
      const pts = [];
      for (let i = 0; i <= 12; i++) { const t = i/12, u = 1 - t; pts.push([u*u*a[0] + 2*u*t*.5 + t*t*b[0], u*u*a[1] + 2*u*t*.5 + t*t*b[1]]); }
      return pts;
    }
    const f = nroads >= 3 ? .78 : 1;
    return [a, [a[0] + (.5 - a[0])*f, a[1] + (.5 - a[1])*f]];
  }

  // ---------- 絵 ----------
  function line(g, pts, S, close) { pts.forEach((q, i) => i ? g.lineTo(q[0]*S, q[1]*S) : g.moveTo(q[0]*S, q[1]*S)); if (close) g.closePath(); }

  // 盾の大きさ（タイルの一辺に対する割合）。2026-12 satou「紋章が見やすいように大きく」で .085 → .1
  const SHIELD_R = .1;
  // タイル（左上 x0, y0・一辺 S）の盾をすべて描く。盤ではミープルを置いたタイルだけ、ミープルの上にもう一度描く（駒に隠れても盾が見える）
  function shields(g, x0, y0, S, vr) {
    const withRoad = vr.pieces.some(p => p.kind === "R");
    for (const ct of vr.pieces) if (ct.kind === "C" && ct.pennant) { const [ax, ay] = shieldAnchor(ct.sides, withRoad); shield(g, x0 + ax*S, y0 + ay*S, S*SHIELD_R); }
  }
  function shield(g, ax, ay, r) {
    g.beginPath(); g.moveTo(ax - r, ay - r*1.1); g.lineTo(ax + r, ay - r*1.1); g.lineTo(ax + r, ay + .2*r);
    g.quadraticCurveTo(ax + r, ay + r*.9, ax, ay + r*1.35); g.quadraticCurveTo(ax - r, ay + r*.9, ax - r, ay + .2*r); g.closePath();
    g.fillStyle = COL.shield; g.fill(); g.strokeStyle = "#fff"; g.lineWidth = r*.22; g.stroke();
    g.strokeStyle = COL.shieldMark; g.lineWidth = r*.32; g.beginPath();
    g.moveTo(ax, ay - r*.75); g.lineTo(ax, ay + r*.95); g.moveTo(ax - r*.65, ay - r*.15); g.lineTo(ax + r*.65, ay - r*.15); g.stroke();
  }

  // g: S×S の 2D コンテキスト。vr: タイルの向き（pieces）
  function paint(g, S, vr) {
    const roads = vr.pieces.filter(p => p.kind === "R"), cities = vr.pieces.filter(p => p.kind === "C");

    // 草原: やわらかいグラデーション（細かい模様は小さい画面で潰れるので描かない）
    const fg = g.createRadialGradient(S*.4, S*.35, S*.1, S*.5, S*.5, S*.8);
    fg.addColorStop(0, COL.fieldHi); fg.addColorStop(1, COL.fieldLo);
    g.fillStyle = fg; g.fillRect(0, 0, S, S);

    // 道: 濃いふち＋明るい中身
    g.lineCap = "butt"; g.lineJoin = "round";
    for (const [w, col] of [[.23, COL.roadEdge], [.16, COL.road]]) {
      g.strokeStyle = col; g.lineWidth = S*w;
      for (const r of roads) { g.beginPath(); line(g, roadLine(r.sides, roads.length), S); g.stroke(); }
    }
    if (roads.length >= 3) {
      g.fillStyle = COL.roadEdge; g.beginPath(); g.arc(S/2, S/2, S*.1, 0, 7); g.fill();
      g.fillStyle = COL.hub; g.beginPath(); g.arc(S/2, S/2, S*.066, 0, 7); g.fill();
    }

    // 都市: 明るい色＋城壁の内側にうすい影＋草原との境だけに太い城壁
    for (const ct of cities) {
      for (const sh of cityShapes(ct.sides, roads.length > 0)) {
        const cg = g.createLinearGradient(0, 0, S, S);
        cg.addColorStop(0, COL.cityHi); cg.addColorStop(1, COL.cityLo);
        g.save(); g.beginPath(); line(g, sh, S, true); g.fillStyle = cg; g.fill(); g.clip();
        g.strokeStyle = COL.shade; g.lineJoin = "round";
        for (const w of [.2, .12]) { g.lineWidth = S*w; for (const wl of sh.walls) { g.beginPath(); line(g, wl, S); g.stroke(); } }
        g.restore();
        g.lineJoin = "round"; g.lineCap = "butt";
        for (const [w, col, dash] of [[.075, COL.wall], [.035, COL.wallStone], [.035, COL.wall, [S*.03, S*.03]]]) {
          g.strokeStyle = col; g.lineWidth = S*w; g.setLineDash(dash || []);
          for (const wl of sh.walls) { g.beginPath(); line(g, wl, S); g.stroke(); }
        }
        g.setLineDash([]);
      }
    }
    shields(g, 0, 0, S, vr);

    // 修道院: 明るい庭＋白い礼拝堂（赤い屋根・十字・扉）。小さい画面でも分かるよう大きめ
    if (vr.pieces.some(p => p.kind === "M")) {
      const k = 1.3, T = (x, y) => [S*(.5 + (x - .5)*k), S*(.5 + (y - .5)*k)];
      g.fillStyle = COL.garden; g.beginPath(); g.arc(S*.5, S*.5, S*.2*k, 0, 7); g.fill();
      g.fillStyle = "rgba(0,0,0,.18)"; g.fillRect(...T(.39, .49), S*.27*k, S*.2*k);
      g.fillStyle = COL.chapel; g.fillRect(...T(.37, .46), S*.26*k, S*.2*k);
      g.fillStyle = COL.roof; g.beginPath(); g.moveTo(...T(.33, .47)); g.lineTo(...T(.5, .31)); g.lineTo(...T(.67, .47)); g.closePath(); g.fill();
      const [dx, dy] = T(.5, .57);
      g.fillStyle = COL.wall; g.beginPath(); g.moveTo(...T(.47, .66)); g.lineTo(...T(.47, .57)); g.arc(dx, dy, S*.03*k, Math.PI, 0); g.lineTo(...T(.53, .66)); g.fill();
      g.strokeStyle = COL.wall; g.lineWidth = S*.012*k; g.lineCap = "round";
      g.beginPath(); g.moveTo(...T(.5, .31)); g.lineTo(...T(.5, .23)); g.moveTo(...T(.465, .26)); g.lineTo(...T(.535, .26)); g.stroke();
    }

    // タイルの境にうすい線（盤上でタイル1枚ずつが数えられる）
    g.strokeStyle = COL.border; g.lineWidth = S*.016; g.strokeRect(S*.008, S*.008, S*.984, S*.984);
  }


  // ---------- ミープル（対戦ページ・クイズ・解説の図・シェア画像で共通） ----------
  // 形は 100×104 の枠。実物の駒を斜め上から見た絵にする（2026-12 satou「実際のミープルを置いているように、斜めから見た見え方に」）:
  // - 立っている駒（都市・道・修道院）: 正面の面をそのまま見せ、厚み（頭・腕の上の面と右の側面）を右上の奥へ。
  // - 寝ている農民（草原）: 頭を左にして地面に横たえ、上の面を手前へ倒して縦につぶし、厚みは下へ見せる。
  // - 実物の駒は厚みが幅の半分以上あるので、厚みははっきり描く。足もとに地面の影。白い縁は側面ごと外側に。
  // scripts/board_svg.py の meeple_svg も同じ数値（tests/test_tile_art.py が meepleSvg と文字列で比べる）。
  const MEEPLE_D = "M50 4C60 4 66 12 66 21C66 27 63 31 60 34L90 44C97 46 99 52 96 58C93 63 88 63 82 61L68 57L82 92C84 97 80 100 75 100L58 100L50 82L42 100L25 100C20 100 16 97 18 92L32 57L18 61C12 63 7 63 4 58C1 52 3 46 10 44L40 34C37 31 34 27 34 21C34 12 40 4 50 4Z";
  const MEEPLE = {
    // 枠の座標 (u, v) → 画面 (a u + c v, b u + d v)（size/100 倍）と、厚み（画面上の奥へのずれ、size に対する割合）
    // shadow: 足もとの影の中心 (x, y) と半径 (rx, ry)。light: 正面の面のグラデーションの向き（枠の座標で、明るい側→暗い側。画面の左上が明るい）
    stand: { m: [1, 0, 0, .9], depth: [.11, -.15], shadow: [.06, .45, .42, .1], light: [10, 0, 90, 100] },
    lie: { m: [0, -.74, 1, 0], depth: [0, .1], shadow: [.02, .33, .5, .11], light: [95, 10, 5, 100] },
    layers: 10,          // 側面を何枚重ねて塗るか
    side: -.4,           // 側面の暗さ（色を黒へ寄せる割合）
    top: [.3, 0, -.15],  // 正面（上）の面のグラデーション（左上→右下、白へ+・黒へ-）
    rim: .5,             // 正面の面のふちの明るさ
  };
  // 色を白（t>0）・黒（t<0）へ寄せる。#rgb・#rrggbb 以外はそのまま返す
  function mix(col, t) {
    let h = String(col).trim();
    if (/^#[0-9a-f]{3}$/i.test(h)) h = "#" + h.slice(1).split("").map(c => c + c).join("");
    if (!/^#[0-9a-f]{6}$/i.test(h)) return col;
    const n = parseInt(h.slice(1), 16);
    const o = [n >> 16, (n >> 8) & 255, n & 255].map(v => Math.round(t >= 0 ? v + (255 - v) * t : v * (1 + t)));
    return "#" + o.map(v => v.toString(16).padStart(2, "0")).join("");
  }
  // (x, y) を中心に大きさ size（px）のミープル: 正面の面の変換行列 [a, b, c, d, e, f] と、厚みの枠内でのずれ [ux, uy]
  function meepleGeom(x, y, size, lying) {
    const P = lying ? MEEPLE.lie : MEEPLE.stand, k = size / 100, [a, b, c, d] = P.m.map(v => v * k);
    const dx = P.depth[0] * size, dy = P.depth[1] * size;
    const e = x - dx / 2 - (a * 50 + c * 52), f = y - dy / 2 - (b * 50 + d * 52);
    const det = a * d - b * c;
    return { m: [a, b, c, d, e, f], unit: [(d * dx - c * dy) / det, (a * dy - b * dx) / det], P, k };
  }
  let meeplePath = null;
  // canvas の g に描く
  function meeple(g, x, y, size, col, lying, alpha = 1) {
    if (!meeplePath) meeplePath = new Path2D(MEEPLE_D);
    const G = meepleGeom(x, y, size, lying), [ux, uy] = G.unit, N = MEEPLE.layers, [sx, sy, rx, ry] = G.P.shadow;
    g.save(); g.globalAlpha *= alpha;
    const base = g.getTransform();
    // 地面の影
    g.fillStyle = "rgba(0,0,0,.28)"; g.beginPath(); g.ellipse(x + sx * size, y + sy * size, rx * size, ry * size, 0, 0, 7); g.fill();
    g.setTransform(base.multiply(new DOMMatrix(G.m)));
    const put = i => g.setTransform(base.multiply(new DOMMatrix(G.m)).translate(ux * i / N, uy * i / N));
    // 白い縁（厚みごと外側に）
    g.strokeStyle = "#fff"; g.lineJoin = "round"; g.lineWidth = Math.min(20, 3.2 / G.k);
    put(N); g.stroke(meeplePath); put(0); g.stroke(meeplePath);
    // 厚み（奥から手前へ重ねる）
    g.fillStyle = mix(col, MEEPLE.side);
    for (let i = N; i >= 1; i--) { put(i); g.fill(meeplePath); }
    // 正面（上）の面
    put(0);
    const gr = g.createLinearGradient(...G.P.light), [t0, t1, t2] = MEEPLE.top;
    gr.addColorStop(0, mix(col, t0)); gr.addColorStop(.55, mix(col, t1)); gr.addColorStop(1, mix(col, t2));
    g.fillStyle = gr; g.fill(meeplePath);
    g.strokeStyle = mix(col, MEEPLE.rim); g.lineWidth = Math.min(4, 1.1 / G.k); g.globalAlpha *= .8; g.stroke(meeplePath);
    g.restore();
  }
  // 数を小数3桁までの短い文字列に（Python 側の _num と同じ）
  const num = v => { const t = v.toFixed(3).replace(/\.?0+$/, ""); return t === "-0" || t === "" ? "0" : t; };
  // 同じ絵の SVG（<g> 1つ）。解説ページの図（board_svg.py の meeple_svg）と同じ文字列になる。uid はページ内で重ならない番号
  function meepleSvg(x, y, size, col, lying, uid) {
    const G = meepleGeom(x, y, size, lying), [ux, uy] = G.unit, N = MEEPLE.layers, [t0, t1, t2] = MEEPLE.top, [sx, sy, rx, ry] = G.P.shadow;
    const use = (i, attr) => `<use href="#mp${uid}"${i ? ` transform="translate(${num(ux * i / N)} ${num(uy * i / N)})"` : ""} ${attr}/>`;
    const edge = `fill="none" stroke="#fff" stroke-width="${num(Math.min(20, 3.2 / G.k))}" stroke-linejoin="round"`;
    let s = `<g class="meeple"><ellipse cx="${num(x + sx * size)}" cy="${num(y + sy * size)}" rx="${num(rx * size)}" ry="${num(ry * size)}" fill="#000" fill-opacity=".28"/>`
      + `<g transform="matrix(${G.m.map(num).join(" ")})">`
      + `<defs><path id="mp${uid}" d="${MEEPLE_D}"/><linearGradient id="mg${uid}" gradientUnits="userSpaceOnUse" x1="${G.P.light[0]}" y1="${G.P.light[1]}" x2="${G.P.light[2]}" y2="${G.P.light[3]}">`
      + `<stop offset="0" stop-color="${mix(col, t0)}"/><stop offset=".55" stop-color="${mix(col, t1)}"/><stop offset="1" stop-color="${mix(col, t2)}"/></linearGradient></defs>`;
    s += use(N, edge) + use(0, edge);
    for (let i = N; i >= 1; i--) s += use(i, `fill="${mix(col, MEEPLE.side)}"`);
    s += use(0, `fill="url(#mg${uid})" stroke="${mix(col, MEEPLE.rim)}" stroke-opacity=".8" stroke-width="${num(Math.min(4, 1.1 / G.k))}"`);
    return s + "</g></g>";
  }

  const hasRoad = vr => vr.pieces.some(p => p.kind === "R");
  root.TileArt = { paint, COL, EM, cityShapes, cityAnchor, shieldAnchor, roadLine, hasRoad, SHIELD_R, shields, MEEPLE_D, MEEPLE, mix, meeple, meepleSvg };
})(typeof self !== "undefined" ? self : this);
