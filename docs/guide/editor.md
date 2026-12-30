# Editor and shortcuts

The left navigation rail switches tasks. The top bar shows the active project, target, clock and run controls. At the bottom, the status bar shows the toolchain or build state, editor position and console control.

## Navigate a large project
<!-- topics: editor projects -->

Press **Ctrl+K** and type a filename or a few words from a command. Select with the arrow keys, press **Enter** to run and **Esc** to dismiss. Available actions depend on the active project and view. Try searching for `contrast` or `reset editor layout`.

![Quick open listing project and editor actions with their shortcuts](images/commands.png)

*Quick open combines files, views and commands. The right column shows the shortcut for repeat use.*

Open a source in Files. **Ctrl+F** finds text in the active file. Use **F3** and **Shift+F3** to navigate, or **Ctrl+H** to replace. **Ctrl+Z** reverses one Replace all operation. With the caret on an identifier, **F12** opens its definition, also in a project file that is not open yet. If several files define the name, the current file comes first. If generated or macro-based names cannot be resolved, search the project instead.

**Ctrl+Shift+F** includes unsaved text from open tabs. Choose a result line and press **Enter** to select the first match on it. Use **Refresh project files** when an external tool changes the file list. Check open unsaved tabs before replacing files from outside Studio.

## Arrange the workspace
<!-- topics: layout editor console -->

![Appearance with high pane contrast and the workspace preview](images/appearance.png)

*The preview shows the differences among Files, the editor, Results and Output. Use the two size controls independently if only the code is too small.*

- In **Settings → Appearance**, choose Dark or Light. Dark uses charcoal and slate panes. Select **High** for more separation between panes or **Standard** for softer backgrounds. Bright colors highlight active selections, signal values and build status. The sun or moon button switches theme directly.
- **Ctrl+1** and **Ctrl+2** toggle Files and Results. At narrow widths they switch between the side panes. Widen the window to see both. Drag a divider or double-click to restore that pane's size.
- **F11** focuses the editor. Press it again to restore the layout. **Ctrl+J** still toggles the console in focus mode. **Reset editor layout** restores the panes, rail and console dimensions while keeping open files and output.
- **Alt+Z** wraps long source lines visually. It leaves saved text and line numbers intact. Console wrapping is independent.

## Diagnose a source error
<!-- topics: lint console editor -->

Save the files and press **F7**. Read the first compiler error in **Problems**. Later errors may follow from that one. Click an underlined file reference to jump to the reported line. Check the preceding line for a missing delimiter, the module header for an incorrect port, or the source list for a missing definition. Run F7 again before rebuilding.

**Output** holds build messages. **Simulation** holds testbench output. **Problems** summarizes diagnostics. Use the funnel to filter by text or severity. Clear filters before assuming a stage has no output. Scrolling back pauses following. Use the down arrow to resume. The bent arrow wraps long lines, while Copy preserves the original lines for the current filter. Turn wrapping off for aligned tables.

A clean lint run only checks what the selected tools accepted. For cells of the device, such as a PLL, it checks the names of ports and parameters. It does not check whether the selected device has the cell. The build does. A failed or missing tool needs repair before you can interpret an empty list as a clean result.

## Keyboard reference
<!-- topics: editor layout lint build simulation -->

![Built-in Getting started and Keyboard shortcuts window](images/shortcuts.png)

*F1 opens this reference inside Studio. These are the Windows labels shown by this build.*

| Keys | Action |
|---|---|
| F1 · Ctrl+K · Ctrl+, | Help · Quick open · Settings |
| Ctrl+N · Ctrl+O | New project · Open folder |
| Ctrl+S · Ctrl+Shift+S | Save tab · Save all |
| Ctrl+Tab · Ctrl+Shift+Tab | Next · previous editor tab |
| Ctrl+F · Ctrl+H · Ctrl+Shift+F | Find · replace · search project |
| F3 · Shift+F3 · Ctrl+G | Next match · previous match · go to line |
| F12 · Ctrl+Space · Ctrl+/ · Ctrl+D | Definition · completion · toggle comment · duplicate line |
| Ctrl+Z · Ctrl+Y · Alt+Z | Undo · redo · wrap source |
| Ctrl+1 · Ctrl+2 · Ctrl+J · F11 | Files · Results · console · editor focus |
| F7 · F5 | Lint · run simulation |
| Ctrl+B · Ctrl+Shift+B | Build · force rebuild |
| F · + / − · ← / → · Ctrl+← / Ctrl+→ · Esc | Waveform: fit · zoom · pan · prev/next change · clear cursor B |
| Ctrl+F · Enter / Shift+Enter · F · + / − | Chip view: find cell or net · next/previous match · fit · zoom |
