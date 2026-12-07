# G1 COLREG clause corpus

This corpus contains the 46 benchmark units whose primary classification is
G1 (Measurable / Objectively Formalizable). All have the workbook's
formalizability label A. The supplied
`COLREG_Formalizability_Benchmark_v2_5groups.xlsx` workbook determines
membership through its `G1 - Measurable` sheet. Secondary classifications
are preserved as metadata.

| Rule | Benchmark units |
| --- | ---: |
| 22 | 4 |
| 23 | 6 |
| 25 | 5 |
| 26 | 7 |
| 27 | 12 |
| 28 | 1 |
| 29 | 4 |
| 30 | 4 |
| 33 | 2 |
| 34 | 1 |
| **Total** | **46** |

Each UTF-8 text file contains one selected benchmark unit. A unit may be a
paragraph, a subparagraph with its introductory wording, or a rule's main
provision. Files are grouped by rule. Names use the rule number and
underscore-separated clause identifiers, such as `Rule23/23_a_ii.txt`
and `Rule28/28_main.txt`.

The manifest has one record per file. It links the workbook Source Key and
original classification and prior-work labels to the relative file path,
source page, source URL, verification status, and SHA-256 of the file bytes.
Blank paragraph and subparagraph values preserve blank workbook cells.

The workbook identifies Rule 22(a) and Rule 23(a)(i)–(iv) as overlapping
earlier work. Their full labels are in the manifest. The existing Rule 22
baseline and Rule 23(a) input remain available for historical comparisons.

For future clause-level experiments, pass the selected text file directly to
the COLREG Extractor and use the manifest Source Key to identify the result.
The G1 classification describes the benchmark and carries no verification
verdict. The files currently have provisional `Workbook-only` status.

[Manifest](manifest.csv) · [Source verification](source-verification.md) ·
[COLREG Consolidated Edition, 2018, Icelandic Transport Authority](https://www.samgongustofa.is/media/log-og-reglur/COLREG-Consolidated-2018.pdf)
