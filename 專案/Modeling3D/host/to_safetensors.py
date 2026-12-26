"""把只有 PyTorch 舊格式的模型檔洗成 safetensors：python -I to_safetensors.py <原檔> <轉好的檔>

舊格式（.bin、.pth、.pt）載入時可以執行夾帶的程式，所以只在這裡讀一次，而且只准讀數字（weights_only=True：夾帶別的東西就直接失敗）。
GPU 使用規則第 4 節「先洗乾淨再用」。由 install.py 用有 PyTorch 的那個 Python 呼叫；原檔和轉好的檔都由 install.py 核對 sha256。
"""
import os
import sys

import torch
from safetensors.torch import load_file, save_file

src, dst = sys.argv[1:3]
found = torch.load(src, map_location="cpu", weights_only=True)
for key in ("state_dict", "model"):                                       # 有些檔案把權重包在一層裡面
    if isinstance(found.get(key), dict):
        found = found[key]
if not found or not all(isinstance(v, torch.Tensor) for v in found.values()):
    raise SystemExit("檔案裡有不是數字的東西，不轉")
found = {k: v.contiguous().clone() for k, v in found.items()}
save_file(found, dst + ".tmp", metadata={"format": "pt"})
back = load_file(dst + ".tmp")
if len(back) != len(found) or not all(torch.equal(back[k], v) for k, v in found.items()):
    raise SystemExit("轉好的跟原檔不一樣，不收")
del back
os.replace(dst + ".tmp", dst)
print(f"轉好了，{len(found)} 個權重都跟原檔一樣")
