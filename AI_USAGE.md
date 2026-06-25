# AI usage

The quest asks me to be open about AI assistance, so here it is.

I used an AI assistant as a coding aid - mostly for scaffolding, boilerplate, and a
first draft of this README. I drove the design decisions, reviewed every line, ran
everything against the real data and a real AWS account, and fixed what didn't work.

## Where I leaned on it
- A first pass at the directory-listing parser and the S3 sync diff logic.
- Drafting the analytics notebook cells.

## Things it got wrong / I had to correct
- It initially used the quest's DataUSA URL as-is. That endpoint now returns 404 -
  I found this by actually calling it and switched to their current backend, then
  checked 2018 still maps to 327,167,439 like the example.
- First cut of the analytics Lambda logged a `NoSuchKey` error on the first SQS
  delivery and only succeeded on the redelivery. I traced it to S3's at-least-once
  notifications / read-after-write timing and added a short retry so it succeeds in
  one invocation.
- It missed the `Q05` period in the BLS data, which is an annual average rather than
  a quarter. I called that out and added both an all-periods and a quarters-only
  version of the best-year report.
