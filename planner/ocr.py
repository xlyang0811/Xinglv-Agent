"""离线截图转写。原图不发送给模型。"""
from functools import lru_cache
from io import BytesIO
from PIL import Image,ImageOps
import numpy as np

@lru_cache(maxsize=1)
def reader():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR()

def extract(data):
    with Image.open(BytesIO(data)) as image:
        if image.width*image.height>24000000: raise ValueError("图片超过 2400 万像素，请裁剪。")
        image=ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((1700,3000))
        result,_=reader()(np.ascontiguousarray(np.asarray(image)[:,:,::-1]))
    return "\n".join(row[1] for row in result or [] if float(row[2])>=.55)
