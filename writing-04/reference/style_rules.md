# Style rules implemented by ck_style.py (mapping table)

All examples are synthetic. Fields missing in the input are omitted, never invented, and reported in verification.csv.

## GB/T 7714-2015 (顺序编码制 numeric; 著者-出版年制 author-year)

| record type | code | pattern |
|---|---|---|
| journal article | [J] | `AUTHORS. Title[J]. Journal, Year, Vol(Issue): Pages. DOI:xx.` |
| book | [M] | `AUTHORS. Title[M]. Place: Publisher, Year.` |
| chapter in book | [M] | `AUTHORS. Title[M]//EDITORS. Book. Place: Publisher, Year: Pages.` |
| conference paper | [C] | `AUTHORS. Title[C]//Proceedings. Place: Publisher, Year: Pages.` |
| thesis | [D] | `AUTHOR. Title[D]. Place: University, Year.` |
| report | [R] | `AUTHORS. Title[R]. Place: Publisher, Year.` |
| standard | [S] | `Title[S]. Place: Publisher, Year.` |
| patent / newspaper | [P] / [N] | as above |
| web page, preprint with URL | [EB/OL] | `AUTHORS. Title[EB/OL]. (Year)[accessed]. URL. DOI:xx.` |
| dataset | [DS] | as web |
| other | [Z] | as web |

- Authors: Western surnames upper case, initials without dots separated by spaces (`SMITH J A`); Chinese names as
  written; more than three authors -> first three + `, et al` (Western) or `, 等` (Chinese).
- Pages with `-`; DOI as `DOI:10.xxxx/yyy.`; unknown place/publisher -> `[S.l.]`/`[s.n.]` (`[出版地不详]`/`[出版者不详]`).
- In-text numeric markers: `[1]`, `[1,3]`, `[2-4]` (3+ consecutive numbers as a range), numbers ascending, as
  superscript when the case asks for 上标 (Markdown `<sup>[1]</sup>`, real superscript in DOCX). Numbering by first
  appearance in the text, figure/table captions counted at their position.
- Author-year: `(SMITH, 2019)` / `(张三等, 2020)`; list ordered by author then year.

## APA 7th

- `Surname, A. B., Surname, C., & Surname, D. (Year). Sentence-case title. *Journal*, *Vol*(Issue), pages. https://doi.org/xx`
- Up to 20 authors listed; 21+ -> first 19, `. . .`, last author. Titles converted to sentence case only when they are
  written in Title Case; acronyms, words with inner capitals, words after a colon and words found capitalised
  mid-sentence in the manuscript (proper nouns) keep their capitals.
- In text: `(Smith, 2019)`, `(Smith & Lee, 2019)`, `(Smith et al., 2019)`, narrative `Smith et al. (2019)`;
  several works ordered alphabetically and separated by `;`; same author(s)+year -> `2019a`, `2019b` (by title).
- Journal titles must be full: abbreviations are expanded only from Crossref `container-title`, otherwise kept and
  flagged for confirmation.

## Vancouver / ICMJE and IEEE

- Vancouver: `Surname AB, Surname C, et al. Title. Journal. Year;Vol(Issue):Pages. doi:xx` (six authors, then et al).
- IEEE: `A. B. Surname, C. Surname, and D. Surname, "Title," *Journal*, vol. V, no. N, pp. P, Year. doi: xx.`
