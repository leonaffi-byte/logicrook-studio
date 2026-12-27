# Connect ports to pins

Map signals to package pins and write the constraint file.

[Watch the video](https://logicrook.dev/videos/501-pin-planner/) (1:21)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Ports on the left, package on the right**

   Your code has port names, and the chip has pins. Here they come together. On the left are the ports. Two have no pin yet. On the right is the package. Filled dots are free, and empty rings are power or configuration.

2. **Select a port, then click a free pin**

   Click a port, here it's the button. Then point at a pin, and you see its bank. All pins in one bank share a supply voltage. Click, and it's assigned. The next open port is already selected.

3. **A pin already in use brings up a warning**

   What if a pin is taken? B1 belongs to an LED. You get a question first, so nothing moves by accident. I cancel, because that LED should stay where it is.

4. **Wrong pins are marked in red**

   You can also type the name of a pin. A1 is for power, so it turns red. The line at the bottom counts it as a mistake, too.

5. **Assign the last port and check voltage**

   I delete that and put the last LED on B2. Then there's the voltage. It has to match what your board uses, so look that up. Here it stays at 3.3 volts.

6. **Apply changes to the constraint file**

   So far, none of your files have changed. Apply to constraints writes the pins into the pin file. Now five of five ports have a pin.

7. **Inspect and save the constraint file**

   Let's look at that file. These lines are new, a pin and a voltage for each port. Save it with Ctrl+S, and the next build uses it.
