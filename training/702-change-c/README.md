# Change the C program

Edit main.c and reload it without rebuilding the FPGA.

[Watch the video](https://logicrook.dev/videos/702-change-c/) (0:56)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Open main.c from the Program card**

   Changing the program doesn't mean building the chip again, and that saves a lot of time. A compiler for the processor was found, that's this line. And main.c is our program.

2. **See what the starter program does**

   It's short. Here it prints the text, and here the speed starts at four.

3. **Edit the text and the starting speed**

   I'll change two things. It should say hello first, and start at seven instead of four. That's all.

4. **Return to System and check the status**

   Back on the System page, we get a hint. The file isn't saved yet, and the board still runs the older program.

5. **Load the new code without an FPGA build**

   One click on Load does the rest. It saves, compiles and sends the program over. It's 888 bytes long, so there's plenty of room left.

6. **Check the live output on the board**

   There's our hello, and the speed is seven. One thing to know, though. After a restart, the old program is back. If the new one should stay, build the FPGA with it.
