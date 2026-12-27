# Compare two builds

Track LUTs and clock speed across runs in build history.

[Watch the video](https://logicrook.dev/videos/609-build-history/) (1:09)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Start with a baseline build**

   Did that change really help? For that, you need something to compare with. This filter was built for performance. It reaches 136 MHz, and takes 548 LUTs.

2. **Change one setting at a time**

   Now I change one thing, and only one. Otherwise, you won't know what made the difference. That's the objective, and I set it to minimum area.

3. **Rebuild with the new objective**

   Then I build again. It takes longer this time, because it tries several ways to get smaller. 134 MHz now, with 492 LUTs.

4. **Open Reports and switch to History**

   You don't have to write these numbers down. Open Reports, over here on the left, and then History. Every build is in there, with the newest on top.

5. **Read the deltas for speed and LUTs**

   First make sure you compare the same project on the same chip. The difference is in brackets. We lost two megahertz and saved 56 LUTs. We only need 40 megahertz, so I'd take that.

6. **Know what Clear history does**

   Clear history empties this list. Your files stay where they are. Only the numbers are kept here, not the builds themselves. So if a result matters to you, save it.
