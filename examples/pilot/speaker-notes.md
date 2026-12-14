## Slide 1

How can we summarize a signal as it changes? Take three consecutive samples and give each the same weight. As each new sample arrives, move the window forward by one place.

## Slide 2

Look at the first three highlighted samples. They are two, eight and five. The final sample, another two, is outside the window. Keep that value in mind for the next step.

## Slide 3

Add two, eight and five, then divide the sum by three. The mean is five. What happens when the window moves forward? A two leaves and another two enters. The sum stays the same, so the mean is still five.
