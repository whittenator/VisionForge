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
| Annotator | Also label images and try models |
| Developer | Also create projects, add images, train and download |
| Administrator | Also manage people, workers and the system |
