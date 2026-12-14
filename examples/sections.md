# Moving averages

## Window

For samples $2, 8, 5, 2$, take three at a time.
See @fig:window and @eq:mean.

![Three highlighted samples](window.png "The first window"){#fig:window}

$$
m = (2 + 8 + 5) / 3 = 5 \tag{1}\label{eq:mean}
$$

## Window

- Remove the first sample.
- Include the next sample.

```python
samples = [2, 8, 5, 2]
print(sum(samples[1:]) / 3)
```
