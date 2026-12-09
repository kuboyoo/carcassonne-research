// 計測ページ（measure.html）の1項目を測る Worker（docs/PLAY_DEEP.md「計測ページ」）。項目ごとに作って捨てる（固まっても、ほかの項目は測れる）。
// 受け取る: { ort: { base, js, wasm }, model: 網の URL, ep: "wasm" | "webgpu", threads, shapes: [[局面の数, トークン数], ...], sustainMs }。
// 返す: 途中 { step } と、結果 { result } か { error }。外へは何も送らない（読むのは ONNX Runtime Web と網だけ）。
"use strict";
self.onmessage = async (e) => {
  const { ort: lib, model, ep, threads, shapes, sustainMs } = e.data, result = { isolated: self.crossOriginIsolated, runs: [] };
  try {
    self.postMessage({ step: "runtime" });
    const [js, wasm, weights] = await Promise.all([lib.base + lib.js, lib.base + lib.wasm, model].map(async (u) => new Uint8Array(await (await fetch(u)).arrayBuffer())));
    const ort = await import(URL.createObjectURL(new Blob([js], { type: "text/javascript" })));
    ort.env.wasm.numThreads = threads;
    ort.env.wasm.wasmBinary = wasm.buffer;
    if (ep === "webgpu") {
      const adapter = await self.navigator.gpu.requestAdapter();
      if (!adapter) throw new Error("no WebGPU adapter");
      const info = adapter.info || {};
      result.adapter = { vendor: info.vendor, architecture: info.architecture, device: info.device, description: info.description, maxBufferSize: adapter.limits.maxBufferSize };
    }
    self.postMessage({ step: "session" });
    let t0 = performance.now();
    const session = await ort.InferenceSession.create(weights, { executionProviders: [ep] });
    result.createMs = Math.round(performance.now() - t0);
    const feeds = (n, t) => ({
      tokens: new ort.Tensor("float32", Float32Array.from({ length: n * t * 88 }, () => Math.random()), [n, t, 88]),
      coords: new ort.Tensor("int32", Int32Array.from({ length: n * t * 2 }, () => Math.floor(Math.random() * 10)), [n, t, 2]),
      n_tokens: new ort.Tensor("int32", new Int32Array(n).fill(t - 3), [n]),
      globals: new ort.Tensor("float32", Float32Array.from({ length: n * 60 }, () => Math.random()), [n, 60]),
    });
    for (const [n, t] of shapes) {
      self.postMessage({ step: `${n}x${t}` });
      t0 = performance.now();
      await session.run(feeds(n, t));
      const firstMs = performance.now() - t0, times = [];
      for (let i = 0; i < 5; i++) { const f = feeds(n, t); t0 = performance.now(); await session.run(f); times.push(performance.now() - t0); }
      times.sort((a, b) => a - b);
      result.runs.push({ n, t, firstMs: Math.round(firstMs), medianMs: +times[2].toFixed(1), perSecond: +(1000 * n / times[2]).toFixed(1) });
    }
    if (sustainMs) {  // 続けて回したときの落ち方（発熱）: 8局面 × 128 トークンを回し続け、最初と最後の 10 秒の速さを比べる
      const start = performance.now(), marks = [];
      while (performance.now() - start < sustainMs) {
        await session.run(feeds(8, 128));
        marks.push(performance.now() - start);
        self.postMessage({ step: `${Math.round(marks[marks.length - 1] / 1000)} / ${sustainMs / 1000} s` });
      }
      const rate = (a, b) => +(8 * marks.filter((m) => m >= a && m < b).length / ((b - a) / 1000)).toFixed(1);
      result.sustain = { first10s: rate(0, 10000), last10s: rate(sustainMs - 10000, sustainMs) };
    }
    self.postMessage({ result });
  } catch (err) {
    self.postMessage({ error: String(err && err.message ? err.message : err).slice(0, 500), result });
  }
};
