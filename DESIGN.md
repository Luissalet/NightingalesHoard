# How Nightingale looks

The look is the family's shared theme, `hoard-theme.css` (dark by default, light with `data-theme="light"`). It is copied from the shared kit: change it there, never here. Nothing in the app sets its own colours except the two below.

- **Windows, not pages.** A bar of 40 px with the name, the three functions (Data, Calculation, Functions) and **Search or do**; tables and sections on the left; the work in the middle; what is selected on the right. On a phone the sides become sheets over the work.
- **The table is the main screen.** Rows of 28 px, tabular figures, numbers to the right. The formula bar belongs to the selected cell.
- **Amber means one thing**: what is about to change. In a cell, a column or a step it is the new value; what goes is struck out in grey. The only filled button of a screen is also amber.
- **Data is blue-grey** (`--ng-dato`, and the chart palette in `workbench/charts.py`): it never competes with amber.
- Sections are told apart by a line or by space, not by a box around each. No capital-letter labels, no serif titles, no introductory paragraphs. Actions of an item show on hover or focus, and always on touch.
- System fonts. Exported workbooks embed Source Sans 3 so that they look the same everywhere.

Where it lives: `client/src/index.css` (Data), `fusion/calculation-ui/src/index.css` (Calculation), `fusion/web/style.css` (Functions).
