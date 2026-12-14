"""한국어 RapidOCR을 초기화하고 텍스트와 영역 좌표를 함께 읽는다."""
import os
from rapidocr import RapidOCR, LangRec, OCRVersion, ModelType


def engine():
    return RapidOCR(params={"Rec.lang_type":LangRec.KOREAN,
        "Rec.ocr_version":OCRVersion.PPOCRV5,"Rec.model_type":ModelType.MOBILE,
        "EngineConfig.onnxruntime.intra_op_num_threads":int(os.getenv("TAXLENS_OCR_THREADS", "4"))})


def read(ocr, im, offset=(0,0)):
    # RapidOCR keeps the last mode. A preceding strip retry disabled detection.
    result=ocr(im,use_det=True,use_cls=False)
    x,y=offset
    if not result.txts:
        return []
    return [dict(t=t,score=round(float(s),3),
            b=[int(p[:,0].min())+x,int(p[:,1].min())+y,
               int(p[:,0].max())+x,int(p[:,1].max())+y])
            for t,s,p in zip(result.txts,result.scores,result.boxes)]


def detect(model,im):
    prediction=model.predict(im,imgsz=512,conf=.35,iou=.35,verbose=False)[0]
    boxes=prediction.boxes.xyxy.round().int().cpu().tolist()
    return sorted(boxes,key=lambda b:(b[0]+b[2])/2)
