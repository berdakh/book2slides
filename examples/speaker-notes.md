## Slide 1

How can we summarize a changing signal without using its entire history? Let’s keep just three consecutive samples and give each one equal weight.
When a new sample arrives, we drop the oldest one and calculate the mean again.

## Slide 2

Look at the three green dots in the shaded region. They mark the values two, eight and five. The gray dot on the right sits outside the window, so it doesn’t contribute yet.

## Slide 3

The first three values add up to fifteen. Divide by three and the mean is five. What happens when we shift the window? We lose a two and gain a two, so the mean stays at five.
