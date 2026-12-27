# Find a mistake in the C program

Read a C compiler error in Problems, jump to it and reload.

[Watch the video](https://logicrook.dev/videos/706-c-error/) (0:53)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Introduce a missing semicolon in main.c**

   Let me show you what happens when there's a mistake in the C code. I change the text on line five, and leave out the semicolon at the end. That happens to me often enough without trying.

2. **Press Load and see the build stop**

   Then I press Load. One error. So nothing was sent to the board.

3. **Read the message while the board stays live**

   And the board? It still runs the old program, as if nothing had happened. Down here is the reason. A semicolon is missing in main.c, on line five.

4. **Click the error to jump to the line**

   I click the message, and I'm on the right line. It's marked in red.

5. **Put the semicolon back and reload**

   So the semicolon goes back to where it belongs. And I press Load once more. This time, it compiles, and the new program is sent.

6. **Confirm the fixed program runs**

   There's the new text, with the hello in front. And the list of problems is empty.
