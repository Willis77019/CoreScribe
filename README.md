<p align="center">
  <img src="WorkingCodeParts/SplashImages/CoreScribeSplash_TopPage.jpeg" width="100%" alt="CoreScribe">
</p>

# CoreScribe

**Accelerate core description with AI.** CoreScribe turns photographs of core boxes into a depth-registered, tile-by-tile core description written by Google's Gemini AI and checked by you. It then builds a printable log, a scrolling log movie, a facies scheme and a set of analysis displays.

It is written for sedimentologists and geologists who log clastic or carbonate/evaporite core. It does not replace the geologist: it produces a consistent first-pass description that you review, correct and interpret.

## Get started on Windows (no Python needed)

1. Download `CoreScribe.zip` from the [**Releases**](https://github.com/Willis77019/CoreScribe/releases/latest) page.
2. Right-click the .zip and choose **Extract All...**, into a folder you can write to, such as Documents.
3. Copy `.env.example`, rename the copy to `.env`, open it in Notepad and paste your Gemini key after `GEMINI_API_KEY=`. You can get a free key at [aistudio.google.com/apikey](https://aistudio.google.com/apikey).
4. Double-click **CoreScribe.exe**. The program is not signed, so Windows may show "Windows protected your PC": choose **More info**, then **Run anyway**.

Keep `CoreScribe.exe` and the `CoreScribe_files` folder together.

The [user manual](CoreScribe%20user%20manual%20v1.0.docx) covers every step.

## Video tutorial and example project

- **Video:** [CoreScribe Tutorial on YouTube](https://youtu.be/5RoVIHh-BJg), a detailed, step-by-step guide to using CoreScribe.
- **Example project:** the worked project files used in the video, to explore or experiment with: [Willis_Wheatstone2.zip on Google Drive](https://drive.google.com/file/d/1EXSR0GAysP8AWgwgxJRDTVvP2FncWeDX/view?usp=drive_link). **This is a large download (about 10 GB)**, and you need at least as much free space again to extract it.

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

For Windows, with Python 3.12 or 3.13 from [python.org](https://www.python.org/downloads/) or Anaconda. CoreScribe opens in its own windows; VS Code or Jupyter is only used to start it.

### 1. Download the code and add your Gemini key (once)

1. On the GitHub page, click the green **Code** button, then **Download ZIP**.
2. Right-click the .zip, choose **Extract All...**, and extract it to a folder such as Documents. Find the folder that contains `README.md`, `requirements.txt` and `WorkingCodeParts`. This is the **CoreScribe folder** used below (it may be named `CoreScribe-main`, inside another folder of the same name).
3. Open Notepad and type one line, using your own key from [aistudio.google.com/apikey](https://aistudio.google.com/apikey):

   ```
   GEMINI_API_KEY=paste_your_key_here
   ```

4. Choose **File > Save As**, go to the CoreScribe folder, set **Save as type** to **All files**, and name the file `.env` (with the dot, and no `.txt` on the end).

Then follow **either** 2A or 2B.

### 2A. VS Code

1. Install the **Python** extension by Microsoft (Extensions icon on the left bar), if you do not have it.
2. Choose **File > Open Folder...** and select the CoreScribe folder.
3. Press **Ctrl+Shift+P**, type `Python: Select Interpreter`, and pick your Python 3.12 or 3.13.
4. In the file list, open `WorkingCodeParts`, then click `00-Startup.py`.
5. Install the packages (first time only): choose **Terminal > New Terminal**, type this line and press Enter:

   ```
   python -m pip install -r requirements.txt
   ```

6. Click the **Run** triangle at the top right of the `00-Startup.py` tab. The CoreScribe window opens.

Next time, open the folder and repeat steps 4 and 6.

### 2B. Jupyter Notebook or JupyterLab

Run Jupyter on your own computer; an online service such as Google Colab cannot show the CoreScribe windows.

1. Start Jupyter, go to the CoreScribe folder, and create a new Python 3 notebook **in that folder**, beside `requirements.txt`.
2. Install the packages (first time only). Paste this into a cell and press **Shift+Enter**:

   ```
   %pip install -r requirements.txt
   ```

   When it finishes, choose **Kernel > Restart**.
3. Paste this into a new cell and press **Shift+Enter**:

   ```
   import sys
   !"{sys.executable}" WorkingCodeParts/00-Startup.py
   ```

The CoreScribe window opens; look behind your browser if you do not see it. The cell shows `[*]` for as long as CoreScribe is open, which is normal. Messages from the program appear below the cell.

Next time, open the same notebook and run only the cell in step 3.

### If it does not start

| Message | What to do |
|---|---|
| `No module named 'cv2'` (or another name) | The packages went into a different Python. In VS Code, repeat steps 3 and 5 in a new terminal; in Jupyter, repeat step 2 |
| `python` is not recognized (VS Code terminal) | Close the terminal, repeat step 3, and open a new one. With Anaconda, you can instead run the install line from **Anaconda Prompt**, after typing `cd` and the path of the CoreScribe folder |
| `No such file or directory: 'requirements.txt'` | VS Code or the notebook is not in the CoreScribe folder |
| The project box shows `missing` for the Gemini key file | `.env` is in the wrong folder, or was saved as `.env.txt`. In File Explorer, turn on **View > Show > File name extensions** to check |

### Build the Windows program

To build the Windows program yourself, make a virtual environment in `.venv`, then:

```
.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.venv\Scripts\python.exe build_exe.py --no-console --zip
```

## Help test CoreScribe

CoreScribe is at an early stage, and testers and co-developers are welcome. So far it has been tested on:

- a few longer cores through shallow-marine deposits
- very short deep-water and carbonate examples

**Other types of deposits** will need a modified background prompt (the project's `Background.txt`), and may eventually need changes to the Python data templates.

**Different questions** may also need different prompts. Two people working on the same core might focus on different things, such as basic sedimentary structures, or more advanced diagenetic or ichnologic relationships.

If you find CoreScribe useful, please share what you learn:

- **[Discussions](https://github.com/Willis77019/CoreScribe/discussions):** your experiences, questions, ideas and example background prompts. It helps to mention the type of deposit and what you were trying to describe.
- **[Issues](https://github.com/Willis77019/CoreScribe/issues):** bugs. Please include the step you were on and any error message.
- **Pull requests:** code improvements. For larger changes, please start a discussion first.

Please do not post confidential core photos or data, or your Gemini key.

## License and author

GNU General Public License v3; see [LICENSE](LICENSE).

Developed by Brian J. Willis, Willis Geoscience, Longmont, Colorado. [LinkedIn](https://www.linkedin.com/in/brian-willis-98488434)
