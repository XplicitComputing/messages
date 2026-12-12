// smoke test: syntax-check the deck script and exercise mdToHtml on a real README
const fs = require('fs');
const html = fs.readFileSync(__dirname + '/index.html', 'utf8');
const script = html.match(/<script>([\s\S]*)<\/script>/)[1];

// 1) full-script syntax check (compile only, no execution)
try { new Function(script); console.log("JS syntax: OK"); }
catch (e) { console.log("JS SYNTAX ERROR:", e.message); process.exit(1); }

// 2) exercise the markdown renderer against a real app README
const mdPart = script.slice(script.indexOf('function esc'),
                            script.indexOf('/* ------------------------------------------------------------- rendering */'));
const runMd = new Function(mdPart + '\nreturn mdToHtml;');
const mdToHtml = runMd();

// usage: node test-render.js /path/to/messages/apps/visualization/xc-viz/README.md
const readmePath = process.argv[2] ||
  __dirname + '/../xcmessages-test/apps/visualization/xc-viz/README.md';
const readme = fs.readFileSync(readmePath, 'utf8');
const out = mdToHtml(readme, '/media/visualization%2Fxc-viz/');
console.log("rendered", out.length, "chars");
for (const tag of ['<h2>', '<h3>', '<pre><code>', '<table>', '<ul>', '<li>', '<img', '<a href']) {
  const n = (out.split(tag).length - 1);
  console.log(`  ${tag.padEnd(14)} x${n}`);
}
const img = out.match(/<img[^>]*src="([^"]+)"/);
console.log("first img src:", img && img[1]);
console.log("no stray <script>:", !out.includes('<script'));
