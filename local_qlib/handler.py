from qlib.contrib.data.handler import Alpha158
from qlib.contrib.data.loader import Alpha158DL


class Alpha158NoVwap(Alpha158):
    """Alpha158 variant for custom daily bars without a VWAP field."""

    def get_feature_config(self):
        conf = {
            "kbar": {},
            "price": {
                "windows": [0],
                "feature": ["OPEN", "HIGH", "LOW"],
            },
            "rolling": {},
        }
        return Alpha158DL.get_feature_config(conf)
