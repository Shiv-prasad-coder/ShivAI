SHIVAI EARLY-STOPPING TRAINING PATCH

Use this patch after the dataset merge has completed successfully.
It replaces only model/train.py. It does not change model architecture,
tokenizer, data_loader, or dataset.

1. From the ShivAI project root, back up the current train script:
   Copy-Item .\model\train.py .\model\train_before_earlystop.py

2. Extract this ZIP into the ShivAI project root and allow overwrite of
   model\train.py.

3. Back up your current final checkpoint (optional but recommended):
   Copy-Item .\shivai_model.pth .\shivai_model_before_expansion.pth

4. Run training:
   python -m model.train

The script visits each training conversation once per epoch, dynamically
pads batches, evaluates the full train and validation sets every five epochs,
reduces the learning rate when validation loss plateaus, and stops after four
evaluations without meaningful validation improvement.

At completion:
- shivai_model.pth = best validation checkpoint (used by model.generate)
- shivai_best_model.pth = best validation checkpoint
- shivai_last_model.pth = final epoch checkpoint

Run generation with:
   python -m model.generate
