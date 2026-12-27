# Find your way in a larger design

Jump between files, definitions, symbols and line numbers.

[Watch the video](https://logicrook.dev/videos/202-navigate/) (1:12)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **A project with several source files**

   With two files, clicking around is fine. With seven, like in this serial port project, it starts to get on your nerves. So here are four ways to move around that beat hunting through tabs.

2. **Quick open: jump to any file**

   Ctrl+K opens a search box. Type a piece of the file name, and the list shrinks with every letter. On the right you can see what kind of entry it is. Enter opens the buffer module.

3. **Quick open also runs commands**

   The same box runs commands. I type hide results, and next to the command is its own shortcut, handy for next time. Press Enter, and the results pane folds away.

4. **F12 jumps to a definition**

   Back in the top module. This line uses baud_gen, and I'd like to see how that one is written. F12 opens its definition, even if the file was closed. Ctrl+Shift+Tab takes us one tab back.

5. **Scan a file with the Outline**

   For a long file there's the Outline in the toolbar. It lists what the file contains, with line numbers. Click an entry, and you're on that line.

6. **Go to a line number with Ctrl+G**

   And when a log complains about some line, press Ctrl+G and type the number. Twenty-nine, in our case. Enter, and there's the block. Learn these four, and you'll rarely search for a tab again.
