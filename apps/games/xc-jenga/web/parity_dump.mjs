// parity_dump.mjs — stdin JSON {layers, ops} -> canonical state dump on stdout.
// Ops: {op:'pull',id} | {op:'place',slot} | {op:'settle'} | {op:'cpu'}
// Consumed by ../parity.py; must stay in lockstep with jenga_core.py semantics.
import * as J from './jenga.js';

let input = '';
process.stdin.on('data', d => input += d);
process.stdin.on('end', () => {
    const { layers, ops } = JSON.parse(input);
    const state = J.createTower(layers);
    const events = [];
    for (const op of ops) {
        if (op.op === 'pull') J.pullBlock(state, op.id);
        else if (op.op === 'place') J.placeBlock(state, op.slot);
        else if (op.op === 'settle') events.push(...J.settle(state));
        else if (op.op === 'cpu') { const id = J.chooseCpuBlock(state); if (id !== null) J.pullBlock(state, id); }
    }
    const r6 = v => Math.round(v * 1e6) / 1e6;
    console.log(JSON.stringify({
        blocks: state.blocks.map(b => [b.id, b.layer, b.slot, r6(b.x), r6(b.z), r6(b.y), b.yaw, b.state]),
        held: state.held, over: state.over, collapse: state.collapse, moves: state.moves,
        events: events.map(e => [e.type, e.id, r6(e.fromX), r6(e.fromZ), r6(e.fromY),
                                 r6(e.toX), r6(e.toZ), r6(e.toY),
                                 e.dirX === undefined ? null : r6(e.dirX),
                                 e.dirZ === undefined ? null : r6(e.dirZ)]),
    }));
});
