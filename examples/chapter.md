# How a moving average works

A three-sample moving average gives equal weight to three consecutive samples.
The window advances by one sample at a time.

![Four samples with the first three highlighted](window.png)

For samples 2, 8, 5 and 2, the first window has mean 5.
The next window replaces the outgoing 2 with another 2, so the mean stays the same.

$$
m = (2 + 8 + 5) / 3 = 5
$$
