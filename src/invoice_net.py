"""세금계산서 숫자 칸의 CNN과 신뢰도 기준."""
from paths import MODELS
from torch import nn

WEIGHTS = MODELS / "invoice_digits.pt"


MIN_SCORE=.90


def digit_net():
    layers=[]
    for inputs,outputs in ((1,32),(32,64),(64,96)):
        for n in (inputs,outputs):
            layers.extend([nn.Conv2d(n,outputs,3,padding=1,bias=False),
                           nn.BatchNorm2d(outputs),nn.ReLU(inplace=True)])
        layers.append(nn.MaxPool2d(2))
    return nn.Sequential(*layers,nn.Flatten(),nn.Dropout(.3),nn.Linear(96*3*3,10))
