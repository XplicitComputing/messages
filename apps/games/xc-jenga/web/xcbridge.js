// xcbridge.js — XC-Messages apps-ecosystem bridge for jenga3d.
//
// The game core stays pure; this module is the only place that knows about
// host-facing envelopes. Events are plain JSON objects shaped like an
// XC-Messages app message (app + schema + sequence), and snapshots export /
// import as a single JSON document so a host app can stage, replay or diff
// a game without a GPU. No protobuf dependency: the wire shape is documented
// here and versioned by `schema`.
import { restore } from './jenga.js';

export const APP_ID = 'jenga3d';
export const EVENT_SCHEMA = 'xc.jenga.event/1';
export const SNAPSHOT_SCHEMA = 'xc.jenga.snapshot/1';

export function createBridge() {
    let seq = 0;                                   // event sequence [-]
    const log = [];                                // ring of recent events (bounded)
    return {
        log,
        emit(type, payload = {}) {                 // -> envelope object
            const env = { app: APP_ID, schema: EVENT_SCHEMA, seq: seq++,
                          t: Math.round(performance.now()), type, payload };
            log.push(env);
            if (log.length > 200) log.shift();     // keep the panel light [-]
            return env;
        },
        exportSnapshot(state) {
            return { app: APP_ID, schema: SNAPSHOT_SCHEMA,
                     exportedAt: new Date().toISOString(), state };
        },
        importSnapshot(doc) {                      // -> restored core state
            if (!doc || doc.app !== APP_ID || doc.schema !== SNAPSHOT_SCHEMA)
                throw new Error('not a jenga3d snapshot');
            return restore(doc.state);
        },
    };
}
