# Turn a diagram into Verilog

Save the diagram JSON, export Verilog and check it in the editor.

[Watch the video](https://logicrook.dev/videos/507-diagram-export/) (0:54)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Save the diagram as JSON first**

   The diagram only exists in this window until you save it. Click Save diagram and give it a name. This line tells you where it went.

2. **Export a standalone Verilog file**

   Maybe you want to use it somewhere else. Export Verilog writes a single file, and all the blocks are inside.

3. **Add graph_top.v to your project**

   To use it in this project, click Add to project instead. Now graph_top.v is listed with your sources.

4. **Inspect the generated top module**

   Let's read it. At the top are the ports: clock, reset, and the output of every block. Below that are the three blocks, connected as in the picture.

5. **Bundled modules appear right below**

   Further down are the blocks themselves, each of them once. So don't add the same blocks to the project again. The check would complain about duplicates.

6. **Check the exported Verilog with F7**

   Press F7, and there are no errors and no warnings. It's normal Verilog now, ready to simulate or build.
