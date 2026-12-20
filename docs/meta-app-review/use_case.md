# threads_keyword_search: use-case description (paste into App Review)

**App:** GROUND (research), App ID 1140015819063800
**Permission requested:** threads_keyword_search (advanced access). Also uses threads_basic.

## How the app uses the permission

GROUND is a final-year research project at Redeemer's University, Nigeria. It builds a model that
estimates flood risk for 55 small areas (about 0.6 km² each) in Yaba and Bariga, Lagos. Lagos has no
public record of where and when streets flooded, so the model has almost nothing to learn from. People
in Lagos often post on Threads when their street floods ("Herbert Macaulay Way is flooded again").

The app runs keyword searches for public posts that combine a flood word with a place name in Yaba or
Bariga, such as "Yaba flood" or "Bariga flooded". Searches are limited to the days with the heaviest
measured rainfall between January 2024 and July 2025, about 35 days, with 8 place names per day. That is
roughly 300 searches in total, far below the 2,200-per-day limit.

Each post found becomes a candidate in a review sheet. A member of the research team reads it and
accepts it only if it describes a real flood at a specific place and time. Accepted posts are reduced to
a date, a place and a severity level (for example "road impassable") and become training labels.
Rejected posts are discarded.

## What we do not do

- We do not publish, repost, reply to, like or quote any post.
- We do not request or store author profiles, follower data or author IDs. @handles, phone numbers,
  e-mail addresses and links are masked in stored text.
- Account names appear only in post links, which stay in the private review sheet so a reviewer can
  open the post. They are never copied into the research dataset, thesis or any publication.
- We do not use the data for advertising, profiling or decisions about individuals.
- All Threads data is deleted when the project ends, no later than 31 December 2027.

## Who uses the app

Only the four members of the research team, through a command-line research tool. There are no
end users and no public interface.

## Links

- Privacy policy: PRIVACY_URL
- Data deletion instructions: DELETION_URL
