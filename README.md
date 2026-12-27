<p align="center">
  <img src="WorkingCodeParts/SplashImages/CoreScribeSplash_TopPage.jpeg" width="100%" alt="CoreScribe">
</p>

# CoreScribe

**Accelerate core description with AI.** CoreScribe turns photographs of core boxes into a depth-registered, tile-by-tile core description written by Google's Gemini AI and checked by you. It then builds a printable log, a scrolling log movie, a facies scheme and a set of analysis displays.

It is written for sedimentologists and geologists who log clastic or carbonate/evaporite core. It does not replace the geologist: it produces a consistent first-pass description that you review, correct and interpret.

## Get started on Windows (no Python needed)

1. Download `CoreScribe.zip` from this repository's **Releases** page (right-hand side of the GitHub page).
2. Right-click the .zip and choose **Extract All...**, into a folder you can write to, such as Documents.
3. Copy `.env.example`, rename the copy to `.env`, open it in Notepad and paste your Gemini key after `GEMINI_API_KEY=`. You can get a free key at [aistudio.google.com/apikey](https://aistudio.google.com/apikey).
4. Double-click **CoreScribe.exe**. The program is not signed, so Windows may show "Windows protected your PC": choose **More info**, then **Run anyway**.

Keep `CoreScribe.exe` and the `CoreScribe_files` folder together.

The [user manual](CoreScribe%20user%20manual%20v1.0.docx) covers every step.

## What it does

| Step | |
|---|---|
| 1. Stitch | Outline the core in each box photo; it is straightened into depth-named core strips |
| 2. Tile | Cut the strips into short depth tiles (0.5 ft or 0.2 m) |
| 3-4. Helpers | Context pictures and the Gemini call; Step 5 runs these for you |
| 5. Interpret and review | Gemini describes each tile; you check, correct, redo or save. **This is the main step** |
| 6. Finished tiles | Redraw the log rows, if needed |
| 7. Print log | A continuous log as PDF |
| 8. Movie | A scrolling log as MP4 |
| 9. Core summary | Facies, well logs, e-facies, analysis displays, and files for AI chats |

## Your data and Google

The interpretation steps send your core-photo tiles and your background text to Google Gemini. Check that you are allowed to share the core images, and read Google's terms for the type of key you use, before working on confidential core.

## Run from the Python source

Needs Windows and Python 3.12.

```
pip install -r requirements.txt
python WorkingCodeParts/00-Startup.py
```

Put the `.env` file with your key in the top folder, beside this README.

To build the Windows program yourself, make a virtual environment in `.venv`, then:

```
.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.venv\Scripts\python.exe build_exe.py --no-console --zip
```

## License and author

GNU General Public License v3; see [LICENSE](LICENSE).

Developed by Brian J. Willis, Willis Geoscience, Longmont, Colorado. [LinkedIn](https://www.linkedin.com/in/brian-willis-98488434)
