## Slide 1

Imagine watching a signal change over time. How could we summarize the most recent measurements without keeping the whole history? Let’s try a moving average.

## Slide 2

A window is simply the group of measurements we are using right now. Each of the three values contributes equally. At the next step, the oldest value leaves and a new one enters.

## Slide 3

Focus on the three green points. The first is two, the second is eight and the third is five. The gray point on the right sits outside the shaded window, so we leave it out for now.

## Slide 4

Start at the current sample and work backward. Add the measurements in the window, then divide by the window length. We call that length capital N. Here it is three.

## Slide 5

Two plus eight plus five gives fifteen. Dividing by three gives a mean of five. Keep that result in mind as we move the window.

## Slide 6

What happens when we replace the first two with another two? The sum stays at fifteen, and the window still holds three values. The average stays at five.
