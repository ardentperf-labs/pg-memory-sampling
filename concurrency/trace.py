"""Timestamp the first memory request and the end of each dispatch loop."""
from pathlib import Path

for name in ('inline', 'paced', 'direct_inline', 'direct_paced'):
    path = Path(name) / 'src/pgsentinel.c'
    src = path.read_text()
    pos = src.index('static void\nrequest_memory_sample')
    src = src[:pos] + 'static TimestampTz first_request;\n\n' + src[pos:]
    pos = src.index('\tif (!proc)', pos)
    src = src[:pos] + '''	if (!first_request)
		first_request = GetCurrentTimestamp();
''' + src[pos:]
    end = '\tExecDropSingleTupleTableSlot(slot);' if name.startswith('direct') else '\t\tSPI_finish();'
    pos = src.index(end, src.index('request_memory_sample(', pos))
    src = src[:pos] + '''	if (first_request)
	{
		fprintf(stderr, "DISPATCH %lld %lld %lld\\n", (long long) ash_time,
				(long long) first_request, (long long) GetCurrentTimestamp());
		first_request = 0;
	}
''' + src[pos:]
    path.write_text(src)
