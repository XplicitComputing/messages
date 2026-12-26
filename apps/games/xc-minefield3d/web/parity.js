// parity.js — writes a seeded game's mine placement so Python can verify bit-exact PRNG parity.
// Run: node web/parity.js   (then from ms3d/: python3 parity.py)
"use strict";
const fs = require("fs");
const MS = require("./game.js");

const g = new MS.Game(8, 15, 42);                 // canonical config shared with parity.py / game3d tests
const first = MS.unfold(4, 3, 5, 8, 8);           // x-fastest fold: n = k*64 + j*8 + i = 348 [-]
g.reveal(first);                                  // triggers placeMines with first-click safety

const mines = [];
for (let c = 0; c < g.mines.length; c++) if (g.mines[c]) mines.push(c);
fs.writeFileSync(__dirname + "/parity_js.json", JSON.stringify({ n: 8, m: 15, seed: 42, first, mines }));
console.log(`parity_js.json written: ${mines.length} mines, first=${first}`);
