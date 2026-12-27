# Work without internet

Install a chip database from a file and build offline.

[Watch the video](https://logicrook.dev/videos/904-cli-offline/) (0:55)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Check which chip families are installed**

   Some lab computers have no internet, and for good reasons. You can still work on them. This command lists the chip data on the computer. iCE40 is missing.

2. **Builds stop when chip data is missing**

   What happens if I build anyway? It stops right away, and tells you what's missing and how to get it.

3. **Install the pack from a local file**

   So you download the pack on another computer, and bring it over on a stick, for example. It has to be the pack for your version. I install it from the file. It's about a hundred megabytes, so give it a moment. That's it, and it didn't need a network.

4. **Confirm iCE40 is now installed**

   The list says installed. It's in a folder of your own user, so you don't need an administrator for this.

5. **Run a full verified build offline**

   Now the same build again. It runs right through, and it's verified. Everything happened on this computer, and nothing was sent anywhere.
