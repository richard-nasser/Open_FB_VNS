# Data validation

In-progress notebook that asks whether the project's feature extraction (R-peak detection, heart rate, RMSSD) works on real, noisy EKG with ground truth. It is not finished, and the report makes no accuracy claim from it yet.

## Files

| File | What it is |
| --- | --- |
| `data_validation.ipynb` | The notebook: loads the data, states the validation questions and runs the checks as they are built. |
| `sampling.py` | A sampling helper library that the notebook imports. Its source and license are still to be confirmed. It needs NumPy 2.5 or newer. |

## Data

Planned datasets: the Glasgow University Database (GUDB), which has real motion noise and annotated R peaks, and the MIT-BIH Noise Stress Test Database, which has controlled signal-to-noise ratios. Downloads go in `Data validation/data/`, which is git-ignored, so the data are not in this repository.

## Run

From the repository root:

```
pip install -r requirements.txt
jupyter lab
```

Then open `Data validation/data_validation.ipynb`. The notebook imports `sampling`, so keep `sampling.py` beside it.
