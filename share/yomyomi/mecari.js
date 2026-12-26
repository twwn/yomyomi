// Readings and pitch accents of Japanese text, with Google's Mecari (its own
// WebAssembly build, in mecari/). One JSON line for each line of text, until
// stdin ends: [["橋", [["はし", 2, true]]], ...], that is each word with its parts:
// kana, the mora the pitch falls after (counted from the start of these kana,
// 0 = no fall), start of an accent phrase. No parts: not spoken, as "、".
const fs = require("fs"), folder = __dirname + "/mecari/", CHUNK = 1 << 20;
const items = list => Array.from({length: list.size()}, (_, i) => list.get(i));
(async () => {
  const load = require(folder + "mecari_wasm_wrapper.js");
  const M = await (load.default || load)({locateFile: f => folder + f});
  const model = fs.readFileSync(folder + "mecari_prons_pitch.bin");
  const buffer = new M.AlignedByteBuffer(), at = M.AllocBuffer(CHUNK);
  buffer.reserve(model.length);
  for (let i = 0; i < model.length; i += CHUNK) {
    const part = model.subarray(i, i + CHUNK);
    M.HEAPU8.set(part, at);
    buffer.appendChunkPtr(at, part.length);
  }
  const engine = new M.MecariWebDemoEngine(), loaded = engine.loadModelFromBuffer("m", buffer);
  if (!loaded.ok) throw new Error(loaded.message);
  for await (const line of require("readline").createInterface({input: process.stdin})) {
    if (!line.trim()) { console.log("[]"); continue; }
    const r = engine.analyze("m", line);
    if (!r.ok) throw new Error(r.status.message);
    console.log(JSON.stringify(items(r.value.tokens).map(token => [token.surface,
      items(token.pronParts).filter(p => p.hasAccent).map(p => [p.pronunciation, p.accentType, p.phraseStart])])));
  }
})().catch(e => { console.error("mecari:", e.message || e); process.exit(1); });
