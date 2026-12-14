# Moving averages

## Calculate the first average

A three-sample moving average gives equal weight to the three samples in a window.
The first window contains 2, 8 and 5. The final sample lies outside the window.

![First three samples highlighted](window.png "The three green points are inside the first window.")

$$
m = \frac{2+8+5}{3} = 5
$$

## Slide the window forward

The original samples are 2, 8, 5 and 2. Replace the oldest sample with the incoming sample.
The outgoing and incoming values are both 2, so the sum and mean stay the same.
The new window contains 8, 5 and 2.

$$
m = \frac{8+5+2}{3} = 5
$$
