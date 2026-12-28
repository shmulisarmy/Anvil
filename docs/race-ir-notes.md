# Harbor circuit IR

## Predictions before opening the listing

The question for each operation is whether we need a value or a place to put one.
These are my expectations from the source, independent of the test interpreter.

| main.anvil | Expected stack behavior |
| --- | --- |
| 393 | Start at game. Step through players, first and name. Read just the string. |
| 395–396 | Copy one whole Person into snapshot. For the write, pass the address of players and index 1 to at. From the returned pointer, step through car, engine and fuel. Push 6 and store without reading fuel. |
| 401 | Pass the address of game to current. Advance through car and engine. Save that address without loading an Engine. |
| 422 | The list holds game pointers, so at returns a pointer to a pointer. Read one pointer and store that pointer in active. |
| 450 | The first at supplies the row address directly to the second at. Only the last pointer needs an integer load. |
| 461 | After at, advance to assigned and read the Person pointer stored there. Advance through car and engine. Stop at the address. |
| 467 | Keep the destination address below the second lookup. Only the right side reads fuel. Subtract one and store into the saved destination. |
| 476 | A higher score should skip both tie checks. A lower score should skip the car numbers. Only a tie needs the car numbers. |

## What the listing showed

All eight matched. Instruction numbers refer to the 1,532-entry main listing.

- **900–904** follow three embedded fields with a single string read.
- **917–934** store a whole Person, then separately write 6 through three offsets after the call.
- **965–972** save a pointer to the engine. There is no engine read.
- **1065–1073** read a game pointer once at 1072.
- **1255–1267** pass the row directly between calls, then read an int at 1264.
- **1339–1349** read the assigned pointer at 1346. The next two offsets reach the engine.
- **1386–1407** compute both addresses, read fuel only at 1404, subtract and store.
- **1472–1503** skip to 1502 on a win and 1499 on unequal scores after a failed win. Only a tie reaches 1487–1497.

The two adjacent labels at 1501 and 1502 are harmless. Both paths reach the same
conditional jump. The second pit lookup also makes sense because the source calls
it twice, and a method can have side effects.
