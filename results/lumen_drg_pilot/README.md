# Five-admission GLM base-prompt pilot

GLM-generated ICD-10-CM/PCS codes were passed to the official CMS V43 grouper and compared with MIMIC's recorded HCFA MS-DRG.

| Measure | Count |
|---|---:|
| Admissions | 5 |
| Lumen request attempts reserved | 5 |
| Grouped successfully | 5 |
| Exact DRG matches | 0 |
| Different DRGs | 5 |
| Not comparable | 0 |

Grouped claims with unrecognized generated codes: 3.

The existing base prompt and GLM settings were retained; automatic retries were disabled. This is a pipeline pilot, not an estimate of upcoding. Historical MIMIC grouper versions can differ from V43. POA is assumed Y for every diagnosis.

The admission-level comparison, model responses, and grouper files remain in the protected derived-data run directory. This repository report contains aggregate counts only.
