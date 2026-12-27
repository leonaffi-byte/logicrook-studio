# Search and replace in every file

Rename a signal across a whole project and verify the result.

[Watch the video](https://logicrook.dev/videos/203-search-replace/) (1:10)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Search all files before you rename**

   This signal, step_tick, needs a better name. But who uses it? Put the caret on the name and press Ctrl+Shift+F. Seven lines, in two files.

2. **Check the matches and jump to the first file**

   Have a look at them first. Three are in the top module, and the other four are in tick_gen. Enter opens the first one.

3. **Replace all matches in the active file**

   Ctrl+H opens find and replace, with the old name already filled in. I type clk_tick. It finds four here, because one line has the name twice. Replace all changes them together, and Ctrl+Z would undo it.

4. **See what is still left in the project**

   Escape closes the bar. Then I run the project search once more. It also reads tabs that aren't saved yet, so only the four in tick_gen are left. Enter takes us there.

5. **Finish the rename in the second file**

   Ctrl+H again. Both names are still in there, and all four matches light up. One more Replace all, and the old name is gone.

6. **Save all files and check with F7**

   Ctrl+Shift+S saves both files, and F7 checks them. No errors, no warnings, so everything still connects. I do this after every rename. It finds the wire you forgot.
