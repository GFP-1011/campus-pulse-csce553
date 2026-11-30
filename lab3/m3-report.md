# M3: AWS EC2 Deployment and Performance Comparison

## Purpose and Deployment

The purpose of this assignment is to deploy an application on IaaS and compare its performance with Render and Local. Campus Pulse was deployed on AWS EC2 using a t4g.small instance with 2 vCPUs, 2 GiB RAM, Ubuntu 24.04, and an 8 GiB disk. Nginx forwards requests to one Uvicorn worker managed by systemd. The application uses Supabase PostgreSQL.

## Test Method

The M2 load-testing process was used to test authenticated reads through `GET /api/messages`. Each test used a 10-second warmup, a 60-second measurement period, and at least 30 seconds of rest between tests. The concurrency levels were 1, 4, 8, 16, and 32. The Render baseline from M2 is included for comparison.

Successful RPS means successful requests per second. Average latency and P99 include failed requests. Testing stops when the error rate exceeds 10% or P99 exceeds 5 seconds.

## Results

| Platform | Concurrency | Successful RPS | Average Latency (ms) | P99 Latency (ms) | Error Rate |
|---|---:|---:|---:|---:|---:|
| Local | 1 | 2.334 | 428.4 | 472.2 | 0.00% |
| Local | 4 | 8.908 | 447.4 | 525.5 | 0.00% |
| Local | 8 | 17.719 | 440.5 | 1474.6 | 2.19% |
| Local | 16 | 21.915 | 645.9 | 1653.4 | 10.50% |
| Local | 32 | — | — | — | — |
| AWS EC2 | 1 | 2.157 | 463.5 | 499.7 | 0.00% |
| AWS EC2 | 4 | 9.413 | 424.1 | 499.6 | 0.00% |
| AWS EC2 | 8 | 17.917 | 444.9 | 542.0 | 0.00% |
| AWS EC2 | 16 | 20.991 | 608.5 | 1310.3 | 19.08% |
| AWS EC2 | 32 | — | — | — | — |
| Render (M2) | 1 | 5.382 | 185.8 | 304.6 | 0.00% |
| Render (M2) | 4 | 7.401 | 539.0 | 798.4 | 0.00% |
| Render (M2) | 8 | 6.749 | 1176.6 | 1701.1 | 0.00% |
| Render (M2) | 16 | 6.051 | 2612.1 | 3897.5 | 0.00% |
| Render (M2) | 32 | 6.289 | 4936.2 | 8384.6 | 0.00% |

Local and AWS stopped at concurrency 16 because their error rates exceeded 10%. Their concurrency-32 tests were not performed. Render reached the P99 stopping threshold at concurrency 32.

## Comparison

Render had the lowest latency and highest throughput at concurrency 1. At concurrency 4, AWS had the highest throughput at 9.413 RPS, followed by Local at 8.908 RPS and Render at 7.401 RPS. All three had zero errors at this level.

At concurrency 8, AWS and Local had similar throughput, but AWS had a much lower P99 and zero errors. Local had a 2.19% error rate. Render had lower throughput and higher latency, with zero errors.

At concurrency 16, Local and AWS achieved higher successful throughput than Render, but both had error rates above 10%. Render remained error-free, although its average and P99 latency were higher. Higher throughput therefore did not always mean more reliable service.
