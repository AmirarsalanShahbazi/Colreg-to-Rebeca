# G1 source verification

The benchmark cites *COLREG Consolidated Edition, 2018*, hosted by the
Icelandic Transport Authority. The workspace's outbound HTTPS proxy returned
HTTP 403 during the connection to the official host. The host was outside
the environment's enforced allowlist, so no PDF pages were available for
comparison. [Official PDF](https://www.samgongustofa.is/media/log-og-reglur/COLREG-Consolidated-2018.pdf)

| Manifest verification status | Units |
| --- | ---: |
| Verified | 0 |
| Workbook-only | 46 |
| Discrepancy | 0 |

The discrepancy count records comparisons actually made. Differences
between the workbook and the official PDF could not be assessed. The
corpus preserves the workbook wording, punctuation, apparent transcription
irregularities, and introductory phrases as supplied. All 46 records are
provisional pending comparison with the cited edition.

## Provenance and reproduction

- Supplied file `COLREG_Formalizability_Benchmark_v2_5groups.xlsx`.
- Workbook SHA-256
  `ed787cf2c68b936354e57890f648888eaefd992ae5ff6780f5b163cb24f188e0`.
- Corpus membership and text come exclusively from the 46 data rows of
  `G1 - Measurable`, in sheet order.
- Each Source Key joins to exactly one `Benchmark` row. The manifest copies
  its Source Page and Source URL verbatim. The cited pages span 18–30.
- Encode the selected `Exact Rule Text` cell as UTF-8 and append one LF.
  The manifest hashes these bytes, including the final LF. A Source Key or
  manifest row therefore identifies both the exact workbook transcription
  and the corresponding text file.
- The two sheets agree on the selected units' text, identifiers, titles,
  classification, and previous-work labels.

[Source keys, pages, verification status, and file hashes](manifest.csv)
