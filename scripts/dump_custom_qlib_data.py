#!/usr/bin/env python

from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
import sys

import fire
import pandas as pd
from tqdm import tqdm


ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "deps/qlib/scripts"))

from dump_bin import DumpDataAll  # noqa: E402


class DumpDataAllThreaded(DumpDataAll):
    """Threaded dump_all variant for sandboxed environments."""

    def _get_all_date(self):
        self.logger.info("start get all date......") if hasattr(self, "logger") else None
        all_datetime = set()
        date_range_list = []
        get_date = partial(self._get_date, as_set=True, is_begin_end=True)
        with tqdm(total=len(self.df_files)) as progress:
            with ThreadPoolExecutor(max_workers=self.works) as executor:
                for file_path, ((_begin_time, _end_time), _set_calendars) in zip(
                    self.df_files, executor.map(get_date, self.df_files)
                ):
                    all_datetime |= _set_calendars
                    if isinstance(_begin_time, pd.Timestamp) and isinstance(_end_time, pd.Timestamp):
                        begin_time = self._format_datetime(_begin_time)
                        end_time = self._format_datetime(_end_time)
                        symbol = self.get_symbol_from_file(file_path)
                        date_range_list.append(
                            self.INSTRUMENTS_SEP.join([symbol.upper(), begin_time, end_time])
                        )
                    progress.update()
        self._kwargs["all_datetime_set"] = all_datetime
        self._kwargs["date_range_list"] = date_range_list

    def _dump_features(self):
        dump_func = partial(self._dump_bin, calendar_list=self._calendars_list)
        with tqdm(total=len(self.df_files)) as progress:
            with ThreadPoolExecutor(max_workers=self.works) as executor:
                for _ in executor.map(dump_func, self.df_files):
                    progress.update()


if __name__ == "__main__":
    fire.Fire({"dump_all": DumpDataAllThreaded})
