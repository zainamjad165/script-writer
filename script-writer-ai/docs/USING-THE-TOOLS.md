# Using the new tools

## 1. Turn saved reviews into examples
1. In the app, click **Download all reviews (CSV)** and save the file.
2. From the project folder:
   ```powershell
   python review_examples.py "$HOME\Downloads\feedback.csv" --dry-run
   ```
   `--dry-run` shows what would happen without writing anything.
3. Happy with the report? Run it again without `--dry-run`. The examples go to `examples/from_reviews.json`, and the app reads them automatically.

Notes:
- Only reviews where the expert wrote **her own version** become examples. Add `--include-high-rated` to also use copy rated 4 or 5 that she did not rewrite.
- Add `--strict` to skip examples that fail the automatic checks. Without it they are kept, and the report lists what the checks dislike so you can decide.
- Running it again later only adds new examples. It never duplicates or deletes.
- Reviews saved **before** this update don't contain the extra brief fields (problems it solves, call to action, shots). Those examples will be a little less complete.
- **Read the file before you commit it.** It contains what testers typed, and that may include client details. Keep the repository private.

## 2. Brand profiles, history and downloads (in the app)
- **Brand profiles** save the audience, language, tones, offer, call to action, words to avoid and standing details. **Apply** puts them back in the form.
- There are no accounts, so profiles live in the browser session only. Use **Download my profiles** and load the file next time.
- **History** lists everything created in this visit, with **Use this brief again**.
- Under the results: download as **Word**, **text** or **Markdown**. Shot lists become a table (Time, Visual, Voiceover, On-screen text).

## 3. Automatic tests on every push (GitHub)
The workflow must sit at the **root of the repository** (the outer folder), not in the project folder. From the project folder:
```powershell
Copy-Item -Recurse -Force .\repo-root\.github ..\
Remove-Item -Recurse -Force .\repo-root
git add ../.github .
git status
git commit -m "Add tests workflow"
git push
```
Then open the **Actions** tab on GitHub. A green tick means the tests passed. Dependabot will open a pull request when an action or package needs updating.

## 4. Privacy page
`PRIVACY.md` shows in the app under **Privacy**. Fill in the `[BRACKETS]` (your name, email, how long you keep the log, the date). It is a plain-language starting point, **not legal advice**. Have a lawyer check it before you share the tool publicly.

## 5. Blind test
See `docs/blind-test-guide.md`.

## 6. Making videos
See `docs/MAKING-VIDEOS.md`. It needs no setup to try, and a free Pexels key adds stock footage.
