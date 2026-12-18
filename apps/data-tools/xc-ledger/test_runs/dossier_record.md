# Evidence dossier -- xc-ledger record

* generated 2026-12-17T17:44:19 by xc-ledger 0.1.1
* status: **Complete (21)**

## Credibility evidence matrix

| activity | basis | status | evidence / gap |
|---|---|---|---|
| Context of use | AIAA G-077 / ASME V&V 40 | **gap** | no question recorded in Meta.comments -- supply before review |
| Model formulation verification | AIAA G-077 sec. on code/model verification | **gap** | no xc-modelqa report attached to this record |
| Discretisation verification | mesh quality / topology audit | **evidenced** | xc-meshqa status=Complete; nodes=8 violations=0 defects=0 |
| Solution verification | AIAA G-077 solution verification | **gap** | XC-Messages records iteration counters, not convergence history; attach solver residuals or a grid study |
| Validation evidence | AIAA G-077 / ASME V&V 40 validation activities | **partial** | 2 acceptance criterion/criteria defined (rho op=4 1.3; Cp|Value op=2 0.0); no experimental comparison linked |
| Provenance and traceability | xc-ledger | **evidenced** | 2 artifact(s) identified by SHA-256 and semantic digest; 0 drift note(s) |

### What each activity means

* **Context of use** (AIAA G-077 / ASME V&V 40) -- The question asked of the model, and the decision it supports.
* **Model formulation verification** (AIAA G-077 sec. on code/model verification) -- Structure, references and units are internally consistent (xc-modelqa).
* **Discretisation verification** (mesh quality / topology audit) -- The mesh is sound enough to discretise the equations on (xc-meshqa).
* **Solution verification** (AIAA G-077 solution verification) -- Numerical error is bounded: iteration, residual and grid behaviour.
* **Validation evidence** (AIAA G-077 / ASME V&V 40 validation activities) -- Comparison against experiment for the quantities of interest.
* **Provenance and traceability** (xc-ledger) -- Every input is identified by content, and drift is detectable.

## Systems of record

* **data/aero_bench** -- uid handle `(none)`, series `evidence-demo`, revision 2.1

## Quantities of interest

* `rho` op=4 value=1.3 -- from physical_constants.requirements
* `Cp|Value` op=2 value=0.0 -- from model:incompressible_flow.rules

## Gate evidence

* **xc-meshqa** 0.1.0 -- Complete (21), 2026-12-17T13:55:59; describes cube_hex.xcg

## Artifact inventory

| kind | artifact | bytes | sha256 | semantic sha256 |
|---|---|---|---|---|
| System | `aero_bench.xcs` | 246 | `b349be7a94615c7f` | `7da7e046b6015138` |
| Topology | `cube_hex.xcg` | 248 | `4984d98d60654dac` | `898594c9a31619e0` |

## Findings

* `[L201]` note -- data/aero_bench: Meta.length_units absent; assumed metres (SI) and recorded as an assumption

---

_Credibility is a judgement for the responsible engineer; this document assembles evidence and names gaps. It asserts no conformance to any standard._
