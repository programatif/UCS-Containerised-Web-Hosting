<?php
declare(strict_types=1);
header('Content-Type: text/plain; charset=utf-8');
// The timestamp is generated when the visitor opens the page.
echo "Hello from UCS PHP at " . gmdate('H:i:s') . " UTC";
