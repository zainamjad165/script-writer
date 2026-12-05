# Blind test: this tool against plain ChatGPT

**Why:** it tells you whether anyone has a reason to use the tool. Her buyers already paste briefs into ChatGPT, so "it works" is not enough. It has to be better, or faster to finish.

**What you need**
- One judge: a working copywriter, ideally one who has not seen the tool's output before. Your cousin helped shape the structure, so she is the more biased judge; the professional is the stronger test.
- 10 real briefs (8 is the minimum before a result means anything). Mix product types, English and Roman Urdu, and voiceover and shot-list scripts. Remove client names.
- About two hours.

## Step 1: write both outputs fairly
- **The tool:** enter the brief exactly as a user would, with the default settings. Take the **first** result. Don't press Refine or Fix, and don't pick a favourite.
- **ChatGPT:** open a **new chat for every brief**. Paste the brief the way a client would send it, plus the format request ("30-second script with timestamps"). No clever prompt tricks. Take the **first** answer. Write down which ChatGPT model you used and the date.
- Both writers must get the same information.

## Step 2: fill in the CSV
Copy `docs/blind_test_template.csv`, delete the example row, and add one row per brief: `id`, `brief`, `tool_output`, `chatgpt_output`.

## Step 3: prepare the sheet
```powershell
python blind_test.py prepare briefs.csv
```
This writes two files:
- `blind_sheet.csv`: give this to the judge. Outputs are shuffled into A and B, and nothing says which is which. Half of the briefs have the tool as A, so a lucky shuffle cannot favour a side.
- `blind_key.csv`: **keep this secret** until the judge has finished.

## Step 4: the judge
For each brief, the judge fills in:
- **preferred (A/B/tie):** "Which would you send to the client with the fewest changes?"
- *(optional but valuable)* a rating from 1 to 5 for A and for B
- *(optional but valuable)* how many minutes of editing each would need

Tell the judge not to guess which one is the AI tool.

## Step 5: score it
```powershell
python blind_test.py score blind_sheet.csv blind_key.csv
```
The report shows wins, the win rate, average ratings and edit minutes, and a plain-English verdict.

**How to read it honestly**
- Fewer than 8 clear picks means the result says very little.
- 8 wins out of 10 clear picks is about a 5% chance of happening by luck, so it is borderline. 9 out of 10 is about 1%.
- "No clear difference" is **not** proof the two are equal. With 10 briefs only a big gap shows up.
- If ChatGPT wins, that is useful: improve the rules and the real examples, then run the test again with new briefs.

## Step 6: measure time as well
For 5 real jobs, time how long a finished script takes with the tool and without it. "Saves me 20 minutes per script and I edit lightly" is a result you can build on. A win in the blind test with no time saved is not.
