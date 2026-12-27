# Type less with snippets and completion

Build a Verilog counter with snippets, completion and shortcuts.

[Watch the video](https://logicrook.dev/videos/201-type-less/) (1:16)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Start with the module ports ready**

   I've typed the same always block more often than I'd like to admit. This counter already has its ports, but nothing inside yet. We'll add the logic here and let the editor do most of the typing.

2. **Insert a clocked always snippet**

   Four spaces, then the first letters of always. A list opens by itself. If it ever doesn't, Ctrl+Space brings it up. Choose the clocked version and press Tab. The whole block arrives, already indented.

3. **Complete port and signal names**

   Names work like that too. In the reset branch I type three letters of the output port. The list offers the rest, and Tab takes it. The enable input and the counter line below go in the same way.

4. **Duplicate a line with Ctrl+D**

   The second output looks almost like this one, so I won't type it again. Ctrl+D puts a copy right below the line. Double-click the old name, complete the new one, and change the bit to zero.

5. **Comment out lines with Ctrl+/**

   Sometimes a few lines have to step aside while you test something. Select them and press Ctrl+/. Both turn into comments. Select them again, same keys, and they're back.

6. **Save and check the counter**

   Ctrl+S saves the file, and F7 checks it. No errors, no warnings. The counter is complete, and we typed only a small part of it ourselves.
