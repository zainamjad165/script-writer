# Making videos (free)

The app turns a finished script into a **vertical 720 x 1280 MP4** (Reels, Shorts, TikTok). It uses only free tools.

## What goes into a video
| Part | Where it comes from | Cost |
|---|---|---|
| Joining and drawing the video | ffmpeg (inside the `imageio-ffmpeg` package) and Pillow | free |
| The customer's product pictures (optional) | uploaded in the app, shown with a slow zoom | free |
| Stock footage for lifestyle scenes (optional) | Pexels, with a free API key | free |
| The voice | Microsoft's free Edge voices through `edge-tts` (English and Urdu) | free |
| Roman Urdu turned into Urdu script, so the Urdu voice can read it | one request to the Gemini AI you already use | free (uses 1 request) |
| On-screen text and captions | drawn by the app, with bundled fonts (English and Urdu) | free |

Each part of the script becomes one part of the video. A shot list uses its timestamps, its on-screen text and its voiceover. A plain voiceover script is split into sentences and spread over the reel length, shown as captions.

## What each part shows
- **Scenes about the product itself** (the visual mentions the product, or it is the last part): your pictures, or a colour card with the product name if you uploaded none.
- **Lifestyle scenes** (a runner, a street, a gym): free stock footage if the Pexels key is set; otherwise your pictures; otherwise a colour card.
- You can change any part in **What the video will show**.
- **A stock photo of a "similar product"** is off by default. Switch it on only for scenes where nobody could think it is your product. Showing a different product as yours can mislead customers and break advertising rules.

## One-time setup (for stock footage)
1. Make a free account at pexels.com and get an API key from pexels.com/api.
2. Add it as a secret named `PEXELS_API_KEY`:
   - on Streamlit: App, Settings, Secrets, add `PEXELS_API_KEY = "your-key"`
   - on your computer: add `PEXELS_API_KEY=your-key` to `.env`
3. Without the key the app still works. It just uses pictures and colour cards.

Pexels' free limits (as published) are 200 requests an hour and 20,000 a month. The app remembers searches for an hour, so a video normally needs only a few requests.

## Using it
1. Write a script as usual.
2. Open **Make a video from this script**, choose the version, and upload product pictures if you have them.
3. Choose voice and captions, look at the plan, and press **Make the video**.
4. Watch it, download the MP4, and copy the credits into your post.

## Things to know
- **The voice is free but unofficial.** `edge-tts` uses the voice service built into Microsoft Edge. It needs no account, but it is not a supported product: it can stop working, and its terms for commercial use are not clear. If the voice fails, the video is made with captions only and you are told why. For work you sell, consider recording your own voiceover.
- **Urdu voices:** pronunciation of names, numbers and English words inside Urdu can be off. Have a native speaker listen before posting.
- **Stock footage never shows your product.** Use your own pictures for product shots.
- **Credits:** the app lists the Pexels creators it used. Add them to your post when you can, and read Pexels' license page for the rules (for example, no implying endorsement by people or brands in the footage).
- **Music is not included.** Add it in your editing app, using music you have the right to use.
- **Speed and size:** in my test a 30-second video took about 23 seconds to build on a single CPU core and the file was under 3 MB. Free hosting is shared, so it can be slower. If the app runs out of memory, move it to a host with more (Hugging Face Spaces has a free tier).
- **Limits:** 5 videos per visit, at most 6 pictures (10 MB each), 14 parts and 90 seconds.
- **Privacy:** uploaded pictures are used only while the video is being made, then deleted. They are never sent to the developer's Discord channel. Only a one-line note is (how many parts, how long, whether stock footage was used).

## If something goes wrong
| What you see | What it means |
|---|---|
| "No voiceover: The free voice service could not be reached or has changed." | Microsoft's voice service did not answer. Try again later, or use captions only. |
| "Pexels rejected the API key." | Check the `PEXELS_API_KEY` secret. |
| "The free Pexels limit has been reached for now." | Wait. The video is made with your pictures or cards instead. |
| "No voiceover: the Roman Urdu could not be converted..." | The AI conversion failed (often a free limit). Try again in a minute. |
| "Making the video took too long." | Use a shorter script or fewer parts. |
