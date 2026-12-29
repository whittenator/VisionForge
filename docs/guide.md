# Using VisionForge

A project goes through four steps: **Images, Label, Train, Results**. The bar at the top of a project always tells you what to do next.

## 1. Create a project

Choose what the model should do. This cannot be changed later.

| | You do | The model answers |
|---|---|---|
| **Find objects** | Draw boxes | What is there, and where |
| **Outline objects** | Draw outlines | The exact shape of each thing |
| **Sort whole images** | Pick one class per image | What an image shows |

Finding objects is the usual choice. Outlining takes much longer to label.

List the classes: the things to recognize. Use a few clear ones to begin with.

## 2. Add images

**Add images** takes loose image files, or a zip file. A zip may include labels:

- COCO: the `.json` file and the images
- YOLO: `data.yaml`, with `images` and `labels` folders
- Sorting whole images: one folder per class

Use images like the ones the model will see in real life: same camera, light and distance. Duplicates are skipped.

For recordings, see [Video](#video).

## 3. Label

**Start labeling** opens the next image without labels. Your work is saved as you go.

| Key | |
|---|---|
| `1` to `9` | Choose a class, or change the selected label |
| `Enter` | Done, next image. In a drawing: finish the outline |
| `A` | Accept all suggestions |
| `V` `B` `P` `O` | Select, box, outline, point |
| `Delete` | Delete the selected label |
| `Ctrl+Z` `Ctrl+Shift+Z` | Undo, redo |
| `Space` and drag, mouse wheel | Move, zoom |
| `0` | Fit the image |
| `←` `→` | Previous or next image |
| `?` | All shortcuts |

Good labels matter more than anything else:

- Label **every** object of your classes. A missed one teaches the model to ignore it.
- Draw close to the edges.
- If an image has none of your classes, mark it done anyway. The model learns from that too.

Once you have a model, **Suggest labels** fills in its guesses for you to correct.

**Review.** Select images in the gallery to approve them or send them back with a note. Images that were sent back are not used for training.

**Points** can be drawn and exported, but models are not trained on them yet.

## 4. Train

You need at least 10 finished images. Expect useful results from about 100 per class.

| | |
|---|---|
| **Fast** | For a first try, and for small devices |
| **Balanced** | A good default |
| **Accurate** | The best results, but slowest, and needs the most GPU memory |

VisionForge sets some images aside: some to steer training, and some that are used only for the final score. The model never learns from those, so the score is honest. An image keeps its role in every version, which makes scores comparable.

You can close the page while training runs. If a worker fails, the job continues on its own.

## 5. Results

- **The score.** For objects it is mAP50, and for whole images the share of correct answers. The sentence next to it says what that means in practice.
- **By class** shows which classes need more examples.
- **Where it goes wrong** shows the worst images. Check their labels: a wrong label counts as a mistake.
- **Try it on an image** tests an image of your own.
- **Edit** sets how sure the model must be before it reports something. Higher means fewer mistakes, but more missed.

A score from fewer than about 30 images is only a rough guide.

## 6. Improve it

Under **Improve this model**, **Choose images** finds the unlabeled images the model is least sure about. Label them, then press **Retrain and compare**. Both models are scored on the same images, so you can see whether it helped.

Not every round helps. If the score stops rising, look at the mistakes: the usual cause is inconsistent labels, or a class with too few examples.

## Video

Under **Videos** you add recordings, also of several hours. MP4, MOV, MKV, WebM, AVI and other common formats work. You can use the rest of VisionForge during an upload. If it stops, choose the same file again and it continues.

**Pick a part.** Look through the overview, set a start and an end, and press **Cut this section**. 5 frames per second is enough for most tracking. A section can have up to 3,000 frames, which is 10 minutes at that rate.

![Two objects tracked by a model](images/tracking.png)

**Track objects** (in projects that find objects):

1. Draw a box around an object.
2. Go some frames forward with `Shift` + `→`, and move the box to where the object is now. The frames in between are filled in.
3. Play it with `P`. Where the box is off, correct it there.
4. Where the object leaves, press `E` (**Gone from here**).

| Key | |
|---|---|
| `←` `→` | One frame. With `Shift`, ten |
| `,` `.` | Previous or next frame in which the selected box was set |
| `P` | Play, pause |
| `B` `V` | Draw a new object, select |
| `E` | Gone from here |

Once the project has a model, **Track with your model** does most of this. Then check the result. If one object became two, join them with **Same object as**. If two were mixed up, use **Other object from here**.

**Use the frames.** When every object is tracked, add the frames to your images. One per second is usually enough, because neighboring frames look alike. A frame without a box teaches the model that nothing is there. If you change the tracks later, add the frames again: their labels are updated, except on images you corrected by hand.

All frames of a section are used for the same purpose, either training or scoring. Otherwise the score would look better than it is. So cut several sections, from different times and places. With just one, the score is only a rough guide.

**Run a model on a video** to find and count objects from start to end. You get a video with the objects marked, a count per class, and a table with every position. An object that leaves for more than two seconds counts as a new one when it comes back. Without a GPU this takes long: try a short video first.

In the other kinds of projects you can add single frames and label them like any image.

## Using the model elsewhere

**Download** gives you an ONNX file that runs in most languages and on most devices. The class names, image size and normalization are stored inside it, in the metadata entry `visionforge`:

```python
import json, onnxruntime

session = onnxruntime.InferenceSession("model.onnx")
info = json.loads(session.get_modelmeta().custom_metadata_map["visionforge"])
print(info["task"], info["classes"], info["size"])
```

[`worker/src/vf_worker/predictor.py`](../worker/src/vf_worker/predictor.py) shows how to prepare images and read the output.

## Who can do what

| Role | Can |
|---|---|
| Viewer | Look at everything in projects |
| Annotator | Also label images, track objects and try models |
| Developer | Also create projects, add images and videos, train and download |
| Administrator | Also manage people, workers and the system |
