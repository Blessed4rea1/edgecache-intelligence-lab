# EdgeCache experiment report

_Python 3.13.18 · native core: yes_

## twitter52: 1,000,000 requests, 143,542 unique keys

Hit ratio by cache size (as a fraction of unique keys). **Bold** = best online policy.

| size | fifo | lru | clock | arc | lecar | sieve | s3fifo | Bélády (optimal) |
|---|---|---|---|---|---|---|---|---|
| 0.1% (143) | 0.4699 | 0.5045 | 0.5067 | **0.5149** | 0.5148 | 0.5116 | 0.5099 | 0.6367 |
| 0.5% (717) | 0.5924 | 0.6208 | 0.6214 | 0.6272 | 0.6354 | 0.6329 | **0.6401** | 0.7272 |
| 1.0% (1,435) | 0.6364 | 0.6624 | 0.6629 | 0.6688 | 0.6790 | 0.6784 | **0.6867** | 0.7614 |
| 5.0% (7,177) | 0.7291 | 0.7537 | 0.7526 | 0.7670 | 0.7735 | 0.7687 | **0.7794** | 0.8316 |
| 10.0% (14,354) | 0.7698 | 0.7932 | 0.7926 | 0.8003 | 0.8049 | 0.8027 | **0.8091** | 0.8500 |

At 1.0% cache size, **s3fifo** cuts misses by 13.8% vs FIFO and 7.2% vs LRU; the gap to optimal is 0.0747.

**Miss-ratio curve (MRC):** exact LRU MRC over all sizes in 0.27s (one pass, Mattson stack distances). SHARDS approximation:

| sampling rate | mean abs. error | time |
|---|---|---|
| 10% | 0.0007 | 0.35s |
| 1% | 0.0020 | 0.31s |

## cloudphysics: 113,872 requests, 48,974 unique keys

Hit ratio by cache size (as a fraction of unique keys). **Bold** = best online policy.

| size | fifo | lru | clock | arc | lecar | sieve | s3fifo | Bélády (optimal) |
|---|---|---|---|---|---|---|---|---|
| 0.1% (48) | 0.0879 | 0.0970 | 0.0990 | **0.1230** | 0.1142 | 0.1191 | 0.1214 | 0.1524 |
| 0.5% (244) | 0.1383 | 0.1526 | 0.1550 | **0.1662** | 0.1577 | 0.1637 | 0.1650 | 0.1893 |
| 1.0% (489) | 0.1524 | 0.1620 | 0.1628 | **0.1725** | 0.1636 | 0.1708 | 0.1715 | 0.2073 |
| 5.0% (2,448) | 0.1734 | 0.1754 | 0.1760 | 0.1886 | 0.1749 | 0.1828 | **0.1974** | 0.2968 |
| 10.0% (4,897) | 0.1946 | 0.1951 | 0.1956 | 0.2272 | 0.1957 | 0.2093 | **0.2530** | 0.3710 |

At 1.0% cache size, **arc** cuts misses by 2.4% vs FIFO and 1.2% vs LRU; the gap to optimal is 0.0348.

**Miss-ratio curve (MRC):** exact LRU MRC over all sizes in 0.02s (one pass, Mattson stack distances). SHARDS approximation:

| sampling rate | mean abs. error | time |
|---|---|---|
| 10% | 0.0146 | 0.04s |
| 1% | 0.0267 | 0.04s |

