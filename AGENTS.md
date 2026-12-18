This project is a Python and React based project to run integration tests for the lightweight limbo Minecraft server PicoLimbo (https://github.com/Quozul/PicoLimbo) which is written from scratch in Rust.

# General Rules
If you need to make a choice by yourself, consult with the user first.
Make the most minimal amount of changes to satisfy the request.
If you notice improvements that can be done (inconsistencies, bug fixes, archiectural improvements...), suggest them, do not do them on your own without consulting the user.
Keep your explanations concise and straight to the point.

# Code Style
Follow SOLID principles and best coding practices.
Do not write perishable information in code comments.
Do not explain in comments what the code can already explain by itself.

## Code Quality
Make sure to use the available linter, formatter and test runner to validate your code.
Explicitly type your code.

## Comments
Do not write perishable information in code comments.
Do not explain in comments what the code can already explain by itself.

## Testing
Always write and run unit tests before writing or updating the implementation. We want to see them fail before implementing.
Make sure the unit tests doesn't make any network calls, does not start the API...
Write or update existing tests. Unit tests should not be exhaustive, but instead cover the expected behaviors as well as the edge cases.
